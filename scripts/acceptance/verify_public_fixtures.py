#!/usr/bin/env python3
"""Offline integrity checks for the local public-data acceptance fixtures."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import pathlib
import sys
from collections import Counter

if len(sys.argv) != 2:
    raise SystemExit("usage: verify_public_fixtures.py <fixture-root>")
ROOT = pathlib.Path(sys.argv[1]).resolve()
RAW, INPUTS, REFERENCE = ROOT / "raw", ROOT / "inputs", ROOT / "reference"


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def rows(path: pathlib.Path) -> list[list[str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _is_float(value: str) -> bool:
    try:
        return math.isfinite(float(value))
    except ValueError:
        return False


rna_matrix = rows(INPUTS / "rna/rna_raw_counts_top2000.csv")
rna_metadata = rows(INPUTS / "rna/rna_sample_metadata.csv")
require(len(rna_matrix) == 2001 and len(rna_matrix[0]) == 9, "RNA matrix must be 2,000 genes x 8 samples")
require(rna_matrix[0][0] == "gene_id", "RNA first column must be gene_id")
rna_ids = [r[0] for r in rna_matrix[1:]]
require(len(set(rna_ids)) == 2000 and all(x.startswith("ENSG") for x in rna_ids), "RNA IDs must be unique Ensembl IDs")
require(
    all(len(r) == 9 and all(x.isdigit() for x in r[1:]) for r in rna_matrix[1:]),
    "RNA values must be non-negative integer counts",
)
require(rna_metadata[0] == ["sample_id", "donor_id", "dexamethasone"], "unexpected RNA metadata schema")
require([r[0] for r in rna_metadata[1:]] == rna_matrix[0][1:], "RNA metadata/sample columns mismatch")
require(set(Counter(r[1] for r in rna_metadata[1:]).values()) == {2}, "each donor must have two rows")
require(
    Counter(r[2] for r in rna_metadata[1:]) == {"untreated": 4, "treated_1uM_18h": 4}, "unexpected treatment balance"
)
require(
    all(len({r[2] for r in rna_metadata[1:] if r[1] == donor}) == 2 for donor in {r[1] for r in rna_metadata[1:]}),
    "donor pairing missing",
)

met_matrix = rows(INPUTS / "metabolomics/metabolomics_abundance_matrix.csv")
met_metadata = rows(INPUTS / "metabolomics/metabolomics_sample_metadata.csv")
require(
    len(met_matrix) == 103 and len(met_matrix[0]) == 28,
    "metabolomics matrix must be 102 features x 24 samples plus 4 annotations",
)
require(
    met_matrix[0][:4] == ["feature_id", "metabolite_name", "refmet_name", "measurement_unit"],
    "unexpected metabolomics annotation schema",
)
require(len({r[0] for r in met_matrix[1:]}) == 102, "metabolomics feature IDs must be unique")
require(
    all(len(r) == 28 and all(_is_float(x) for x in r[4:]) for r in met_matrix[1:]),
    "metabolomics values must be numeric",
)
require(
    met_metadata[0] == ["sample_id", "species", "arabidopsis_genotype", "wounding_treatment"],
    "unexpected metabolomics metadata schema",
)
require([r[0] for r in met_metadata[1:]] == met_matrix[0][4:], "metabolomics metadata/sample columns mismatch")
groups = Counter((r[2], r[3]) for r in met_metadata[1:])
require(
    len(met_metadata) == 25 and len(groups) == 4 and set(groups.values()) == {6},
    "expected balanced 2 x 2 x 6 metabolomics design",
)

raw_hashes = {p.name: sha256(p) for p in sorted(RAW.iterdir()) if p.is_file()}
input_hashes = {str(p.relative_to(INPUTS)): sha256(p) for p in sorted(INPUTS.rglob("*")) if p.is_file()}
summary = {
    "raw_sha256": raw_hashes,
    "input_sha256": input_hashes,
    "rna": {"rows": 2000, "samples": 8, "selection": "top total raw count, group-blind, ties gene ID"},
    "metabolomics": {
        "features": 102,
        "samples": 24,
        "design": "2 genotype x 2 wounding, six reported samples per cell; independence unverified",
    },
}
(REFERENCE / "fixture_integrity.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
print(json.dumps(summary, indent=2, sort_keys=True))


def _is_float(value: str) -> bool:
    try:
        return math.isfinite(float(value))
    except ValueError:
        return False

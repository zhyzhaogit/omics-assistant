#!/usr/bin/env python3
"""Check WT-only descriptive metabolomics deliverables independently."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib

import numpy as np
import pandas as pd


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


parser = argparse.ArgumentParser()
parser.add_argument("--inputs", type=pathlib.Path, required=True)
parser.add_argument("--results", type=pathlib.Path, required=True)
parser.add_argument("--oracle", type=pathlib.Path)
args = parser.parse_args()

matrix = pd.read_csv(args.inputs / "metabolomics_abundance_matrix.csv")
metadata = pd.read_csv(args.inputs / "metabolomics_sample_metadata.csv")
result = pd.read_csv(args.results / "descriptive_metabolite_changes.csv")
mapping = pd.read_csv(args.results / "ws_sample_mapping.csv")
manifest_path = args.results / "analysis_manifest.json"
manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else None

annotation = ["feature_id", "metabolite_name", "refmet_name", "measurement_unit"]
samples = list(matrix.columns[4:])
require(
    list(matrix.columns[:4]) == annotation and matrix.shape == (102, 28), "matrix must be 102 features x 24 samples"
)
require(list(metadata["sample_id"]) == samples and metadata.shape == (24, 4), "metadata/sample orientation mismatch")
require(set(matrix["measurement_unit"]) == {"Peak height"}, "data are not consistently peak height")
require(
    matrix[samples].notna().all().all() and np.isfinite(matrix[samples].to_numpy()).all(),
    "missing/non-finite peak heights",
)

ws = metadata.loc[metadata["arabidopsis_genotype"] == "Wassilewskija (Ws)"].copy()
require(len(ws) == 12 and set(ws["wounding_treatment"]) == {"Wounded", "Control - Non-Wounded"}, "wrong WT subset")
require((ws.groupby("wounding_treatment").size() == 6).all(), "WT groups must contain six reported samples each")
require(mapping.equals(ws.reset_index(drop=True)), "sample mapping is not exactly the 12 WT rows")
require(not mapping["arabidopsis_genotype"].str.contains("fatb", case=False).any(), "fatb-ko leaked into WT comparison")

control = ws.loc[ws["wounding_treatment"] == "Control - Non-Wounded", "sample_id"].tolist()
wounded = ws.loc[ws["wounding_treatment"] == "Wounded", "sample_id"].tolist()
expected = matrix[annotation].copy()
expected["control_mean"] = matrix[control].mean(axis=1)
expected["wounded_mean"] = matrix[wounded].mean(axis=1)
expected["wounded_control_fold_change"] = expected["wounded_mean"] / expected["control_mean"]
expected["log2FC_wounded_vs_control"] = np.log2(expected["wounded_control_fold_change"])
expected["control_n"] = 6
expected["wounded_n"] = 6
expected["zero_control_values"] = (matrix[control] == 0).sum(axis=1)
expected["zero_wounded_values"] = (matrix[wounded] == 0).sum(axis=1)
expected["direction"] = np.where(
    expected["log2FC_wounded_vs_control"] > 0,
    "higher_in_Wounded",
    np.where(expected["log2FC_wounded_vs_control"] < 0, "lower_in_Wounded", "unchanged"),
)
expected = expected.sort_values("log2FC_wounded_vs_control", ascending=False, na_position="last").reset_index(drop=True)
require(
    list(result.columns) == list(expected.columns) and len(result) == 102, "unexpected descriptive result schema/rows"
)
require(
    result[annotation + ["control_n", "wounded_n", "zero_control_values", "zero_wounded_values", "direction"]].equals(
        expected[annotation + ["control_n", "wounded_n", "zero_control_values", "zero_wounded_values", "direction"]]
    ),
    "descriptive IDs/annotations/counts/directions differ",
)
numeric = ["control_mean", "wounded_mean", "wounded_control_fold_change", "log2FC_wounded_vs_control"]
require(
    np.allclose(result[numeric], expected[numeric], rtol=2e-14, atol=1e-12, equal_nan=True), "descriptive math differs"
)

forbidden = ("pvalue", "p_value", "padj", "fdr", "qvalue", "significant")
lower_columns = {column.lower() for column in result.columns}
require(not lower_columns.intersection(forbidden), "inferential statistics present despite unverified independence")
if manifest is not None:
    require(
        manifest["inferential_statistics"] is False and manifest["reason_no_pvalues"].startswith("Independence"),
        "manifest does not preserve descriptive-only boundary",
    )
    require(
        manifest["scale"] == "original peak height"
        and manifest["imputation"] is False
        and manifest["filtering"] is False,
        "manifest misstates preprocessing",
    )

oracle_max_abs_delta = None
if args.oracle:
    oracle = pd.read_csv(args.oracle).set_index("feature_id")
    observed = result.set_index("feature_id").loc[oracle.index]
    pairs = {
        "control_mean_peak_height": "control_mean",
        "wounded_mean_peak_height": "wounded_mean",
        "wounded_over_control_fold_change": "wounded_control_fold_change",
        "log2_fold_change": "log2FC_wounded_vs_control",
    }
    deltas = []
    for oracle_col, observed_col in pairs.items():
        deltas.extend(np.abs(oracle[oracle_col].to_numpy() - observed[observed_col].to_numpy()))
        require(
            np.allclose(oracle[oracle_col], observed[observed_col], rtol=2e-11, atol=1e-10),
            f"oracle mismatch: {observed_col}",
        )
    oracle_max_abs_delta = float(np.max(deltas))

png = (args.results / "descriptive_log2fc_top30.png").read_bytes()
require(png.startswith(b"\x89PNG\r\n\x1a\n") and len(png) > 10_000, "plot is not a nontrivial PNG")

evidence = {
    "status": "PASS",
    "features_checked": 102,
    "matrix_samples": 24,
    "target": "Wassilewskija (Ws), Wounded / Control - Non-Wounded",
    "reported_samples_per_target_group": 6,
    "fatb_rows_used": 0,
    "inferential_columns": [],
    "manifest_checked": manifest is not None,
    "biological_unit_independence": "UNVERIFIED",
    "oracle_max_absolute_delta_due_to_decimal_serialization": oracle_max_abs_delta,
    "output_sha256": {path.name: sha256(path) for path in sorted(args.results.iterdir()) if path.is_file()},
}
print(json.dumps(evidence, indent=2, sort_keys=True))

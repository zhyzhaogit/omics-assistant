"""No-network image smoke test; optional outputs use synthetic data only.

Run via container stdin, without mounting host Python, sources or real inputs.
This checks the image environment, not agent behavior or scientific validity.
"""

import argparse
import hashlib
import importlib.metadata
import json
import sys
import sysconfig
from pathlib import Path


def check_imports():
    import unittest
    import unittest.mock

    import numpy.testing
    import statsmodels.api
    from pydeseq2.dds import DeseqDataSet

    path = Path(unittest.__file__)
    assert path.parent == Path(sysconfig.get_path("stdlib")) / "unittest", path
    with unittest.mock.patch.dict({}, {"ready": True}) as patched:
        assert patched["ready"] is True
    numpy.testing.assert_allclose([1.0], [1.0])
    assert statsmodels.api.add_constant([[1], [2]]).shape == (2, 2)
    assert callable(DeseqDataSet)
    assert sys.version_info[:3] == (3, 11, 13)
    return {
        "python": sys.version,
        "unittest": str(path),
        "packages": {
            name: importlib.metadata.version(name) for name in ("numpy", "scipy", "pandas", "statsmodels", "pydeseq2")
        },
    }


def check_synthetic_tasks(output):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd
    from pydeseq2.dds import DeseqDataSet
    from pydeseq2.ds import DeseqStats

    output.mkdir(parents=True)
    rng = np.random.default_rng(20261011)
    genes = [f"gene_{i:03d}" for i in range(200)]
    samples = [f"{group}_{i}" for group in ("control", "treated") for i in range(4)]
    means = np.broadcast_to(rng.uniform(80, 300, 200), (8, 200)).copy()
    means[4:, :10] *= 4
    counts = pd.DataFrame(rng.negative_binomial(40, 40 / (40 + means)), index=samples, columns=genes)
    metadata = pd.DataFrame({"condition": ["control"] * 4 + ["treated"] * 4}, index=samples)
    counts.T.to_csv(output / "counts.csv")
    metadata.to_csv(output / "metadata.csv")
    dds = DeseqDataSet(counts=counts, metadata=metadata, design="~condition", quiet=True, n_cpus=1)
    dds.deseq2()
    stats = DeseqStats(dds, contrast=["condition", "treated", "control"], quiet=True, n_cpus=1)
    stats.summary()
    results = stats.results_df
    assert results.shape[0] == 200
    assert np.isfinite(results[["log2FoldChange", "pvalue"]].to_numpy()).all()
    assert (results.loc[genes[:10], "log2FoldChange"] > 1).all()
    assert results["pvalue"].between(0, 1).all()
    results.to_csv(output / "de_results.csv", index_label="gene")
    normalized = pd.DataFrame(dds.layers["normed_counts"], index=samples, columns=genes).T
    normalized.to_csv(output / "normalized_counts.csv", index_label="gene")
    assert pd.read_csv(output / "normalized_counts.csv", index_col=0).shape == (200, 8)
    fig, ax = plt.subplots()
    ax.scatter(results["baseMean"], results["log2FoldChange"], s=8)
    ax.set(xscale="log", xlabel="Mean normalized counts", ylabel="Log2 fold change", title="Synthetic image smoke test")
    fig.savefig(output / "ma_plot.png")
    plt.close(fig)
    assert (output / "ma_plot.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    # Non-RNA task: continuous intensities, descriptive only (no p/FDR claims).
    intensities = pd.DataFrame(
        {"control_1": [1.5, 6.0], "control_2": [2.5, 10.0], "treated_1": [3.5, 3.0], "treated_2": [4.5, 5.0]},
        index=["metabolite_a", "metabolite_b"],
    )
    summary = pd.DataFrame(
        {"control_mean": intensities.iloc[:, :2].mean(axis=1), "treated_mean": intensities.iloc[:, 2:].mean(axis=1)}
    )
    summary["fold_change"] = summary["treated_mean"] / summary["control_mean"]
    np.testing.assert_allclose(summary["fold_change"], [2.0, 0.5])
    summary.to_csv(output / "intensity_summary.csv", index_label="feature")
    assert all(path.stat().st_size > 0 for path in output.iterdir())
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(output.iterdir()) if path.is_file()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, help="Run synthetic RNA and continuous-intensity tasks into a fresh directory"
    )
    args = parser.parse_args()
    report = check_imports()
    if args.output is not None:
        report["synthetic_outputs"] = check_synthetic_tasks(args.output)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

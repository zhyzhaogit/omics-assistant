"""Offline verification of clinical baseline and dual-engine agreement using the standard library.

Usage: python scripts/replay_dossier.py DOSSIER.zip
Checksums establish internal consistency. The caller supplies a trusted source for
the archive. No archived script is imported, extracted or executed.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import stat
import statistics
from collections import defaultdict
from hashlib import sha256
from io import StringIO
from pathlib import Path
from typing import NamedTuple
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as ZlibError

MAX_BYTES = 100 * 1024 * 1024
# Review the calculation before changing these pins. Stage 1 includes count_inputs.py for bulk runs.
BASELINE_SCRIPT = "a66621d42460cef17ea2f57aff2f88bb4de8015cefe72fcac98148824d9bb249"
DUAL_SCRIPTS = (
    ("python", "44cd0172672e904876f8b443d7d4468bda2fdc44fc9876fcfbb14e31a746cc60"),
    ("r", "829210bcbbd6ffc8a2bce15b013161e42edd2eac38e0550dd9aba19bc0d8c21e"),
    ("python", "daac6b887767a9bafac9c873951720d9581bfb83a7f417eeb1ca3f188dab20f2"),
)


def _unique_object(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _read_archive(path: Path) -> tuple[dict[str, bytes], dict]:
    if path.stat().st_size > MAX_BYTES + 1024 * 1024:
        raise ValueError("archive too large")
    files = {}
    remaining = MAX_BYTES
    with ZipFile(path) as archive:
        if len(archive.infolist()) > 4096:
            raise ValueError("too many members")
        for member in archive.infolist():
            name = member.filename
            if (
                name in files
                or member.orig_filename != name
                or stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG)
                or any(part in ("", ".", "..") for part in name.split("/"))
                or re.search(r"[\\:\x00-\x1f]", name)
                or member.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or member.flag_bits & 1
                or member.file_size > remaining
            ):
                raise ValueError("unsafe archive member")
            files[name] = archive.read(member)
            remaining -= len(files[name])
    checksums = files.pop("CHECKSUMS.sha256")
    expected = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items()))
    if checksums != expected.encode():
        raise ValueError("checksum mismatch")
    metadata = json.loads(files.pop("METADATA.json"), object_pairs_hook=_unique_object)
    if metadata["dossier_version"] != "3.0":
        raise ValueError("unsupported version")
    included = metadata["files_included"]
    if len(included) != len(files) or {item["path"] for item in included} != set(files):
        raise ValueError("unexpected inventory")
    for item in included:
        data = files[item["path"]]
        if item["size_bytes"] != len(data) or item["sha256"] != sha256(data).hexdigest():
            raise ValueError("inventory mismatch")
    lock = json.loads(files["environment_lock.json"], object_pairs_hook=_unique_object)
    for key in ("run_id", "session_id"):
        if not metadata[key] or metadata[key] != lock[key] or metadata[key] != metadata["governance"]["report"][key]:
            raise ValueError("identity mismatch")
    artifacts = {}
    for record in metadata["governance"]["artifacts"]:
        prefix = f".artifacts/{metadata['run_id']}/"
        relative = record["path"].removeprefix(prefix)
        name = "artifacts/" + relative
        if relative == record["path"] or name in artifacts:
            raise ValueError("invalid artifact reference")
        data = files[name]
        digest = sha256(data).hexdigest()
        if record["sha256"] != digest or record["size_bytes"] != len(data):
            raise ValueError("artifact mismatch")
        if re.match(r"[0-9a-f]{64}/", relative) and not relative.startswith(digest + "/"):
            raise ValueError("artifact digest mismatch")
        artifacts[name] = data
    if set(artifacts) != {name for name in files if name.startswith("artifacts/")}:
        raise ValueError("artifact inventory mismatch")
    return files, metadata


def _artifact(files: dict, path: str) -> bytes:
    (data,) = [
        data for name, data in files.items() if re.fullmatch(r"artifacts/(?:[0-9a-f]{64}/)?" + re.escape(path), name)
    ]
    return data


def _input(files: dict, evidence: dict, role: str) -> bytes:
    record = evidence["inputs"][role]
    path = record["path"]
    source = files[path]
    if (
        not source
        or not re.fullmatch(r"inputs/[^./][^/]*\.(?i:csv|tsv|txt)", path)
        or evidence["parameters"][role] != "uploads/" + path.removeprefix("inputs/")
        or record["sha256"] != sha256(source).hexdigest()
        or record["size_bytes"] != len(source)
    ):
        raise ValueError("input mismatch")
    return source


def _rows(data: bytes, delimiter: str = ",") -> csv.DictReader:
    reader = csv.DictReader(StringIO(data.decode("utf-8-sig"), newline=""), delimiter=delimiter, strict=True)
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("invalid columns")
    return reader


def _check_baseline(source: bytes, result: bytes, params: dict) -> None:
    time = params["time_col"] or "os_months"
    event = params["event_col"] or "os_event"
    arm = params["arm_col"] or "treatment_arm"
    if len({time, event, arm}) != 3:
        raise ValueError("invalid column mapping")
    groups = defaultdict(list)
    delimiter = "\t" if params["metadata_path"].lower().endswith(".tsv") else ","
    reader = _rows(source, delimiter)
    identifier = reader.fieldnames[0]
    patients = set()
    covariates = {name.strip(): set() for name in params["covariates"].split(",") if name.strip()}
    for row in reader:
        if None in row or None in row.values() or not row[identifier] or row[identifier] in patients:
            raise ValueError("invalid row")
        patients.add(row[identifier])
        duration = float(row[time])
        observed = float(row[event])
        if not math.isfinite(duration) or duration <= 0 or observed not in (0, 1) or not row[arm].strip():
            raise ValueError("unsupported clinical values")
        for name, distinct in covariates.items():
            if not row[name]:
                raise ValueError("missing covariate")
            if len(distinct) < 2:
                distinct.add(row[name])
        groups[row[arm]].append((duration, observed))
    if len(groups) < 2 or not any(event for group in groups.values() for _, event in group):
        raise ValueError("invalid cohort")
    if any(len(values) < 2 for values in covariates.values()):
        raise ValueError("constant covariate")
    table = _rows(result)
    if table.fieldnames != [arm, "n_patients", "events", "median_followup", "censoring_rate"]:
        raise ValueError("invalid baseline table")
    for row in table:
        values = groups.pop(row[arm])
        n = len(values)
        events = sum(value for _, value in values)
        median = statistics.median(duration for duration, _ in values)
        if (
            None in row
            or int(row["n_patients"]) != n
            or float(row["events"]) != events
            or not math.isclose(float(row["median_followup"]), median, rel_tol=1e-12)
            or not math.isclose(float(row["censoring_rate"]), 1 - events / n, rel_tol=1e-12, abs_tol=1e-15)
        ):
            raise ValueError("baseline mismatch")
    if groups:
        raise ValueError("missing arms")


def _gene_rows(data: bytes, columns: list[str]):
    reader = _rows(data)
    if reader.fieldnames != ["gene", *columns]:
        raise ValueError("invalid gene table")
    seen = set()
    for row in reader:
        gene = row["gene"]
        if None in row or None in row.values() or not gene.strip() or gene in seen:
            raise ValueError("invalid gene row")
        seen.add(gene)
        yield gene, row
    if not seen:
        raise ValueError("empty gene table")


class _Result(NamedTuple):
    effect: float
    pvalue: float
    padj: float
    mean: float | None


def _engine(data: bytes, suffix: str) -> dict[str, _Result]:
    columns = ["log2FoldChange" + suffix, "pvalue" + suffix, "padj" + suffix]
    results = {}
    for gene, row in _gene_rows(data, columns if suffix else ["baseMean", *columns]):
        effect, pvalue, padj = (float(row[key]) for key in columns)
        mean = None if suffix else float(row["baseMean"])
        if mean is not None and (not math.isfinite(mean) or mean < 0):
            raise ValueError("invalid mean")
        if not math.isfinite(effect) or not 0 <= pvalue <= padj <= 1:
            raise ValueError("invalid engine values")
        results[gene] = _Result(effect, pvalue, padj, mean)
    return results


def _check_input_axes(matrix: bytes, metadata: bytes, params: dict, genes: set[str]) -> None:
    condition = params["condition_col"]
    test, ref = params["test_level"], params["ref_level"]
    if not all(isinstance(key, str) and key.strip() for key in (condition, test, ref)) or test == ref:
        raise ValueError("invalid contrast")
    samples = {}
    reader = _rows(metadata, "\t" if params["metadata_path"].lower().endswith(".tsv") else ",")
    if condition not in reader.fieldnames[1:]:
        raise ValueError("missing condition")
    for row in reader:
        sample = row[reader.fieldnames[0]]
        if None in row or None in row.values() or not sample.strip() or sample in samples or not row[condition].strip():
            raise ValueError("invalid sample")
        samples[sample] = row[condition].strip()
    if any(sum(value == level for value in samples.values()) < 2 for level in (test, ref)):
        raise ValueError("missing comparison samples")
    counts = _rows(matrix, "\t" if params["matrix_path"].lower().endswith(".tsv") else ",")
    columns = set(counts.fieldnames[1:])
    identifiers = set()
    for row in counts:
        key = row[counts.fieldnames[0]]
        if None in row or None in row.values() or key in identifiers:
            raise ValueError("invalid matrix row")
        identifiers.add(key)
    if columns != samples.keys():
        columns, identifiers = identifiers, columns
    if columns != samples.keys() or identifiers != genes:
        raise ValueError("matrix identifiers disagree with samples or results")


def _check_agreement(files: dict, evidence: dict, source: bytes, recorded: dict | None) -> None:
    """Recompute stage 3 from paired results. This does not refit either engine."""
    params = evidence["parameters"]
    fdr = params["fdr_threshold"]
    lfc = params["log2fc_threshold"]
    if (
        type(fdr) not in (int, float)
        or type(lfc) not in (int, float)
        or not 0 < fdr <= 1
        or not math.isfinite(lfc)
        or lfc < 0
    ):
        raise ValueError("invalid thresholds")
    python = _engine(_artifact(files, "results/py_de_results.csv"), "")
    r = _engine(_artifact(files, "results/r_de_results.csv"), "_r")
    if python.keys() != r.keys() or len(python) < 2:
        raise ValueError("unpaired engine results")
    if all(result.effect == r[gene].effect and result.padj == r[gene].padj for gene, result in python.items()):
        raise ValueError("unpaired or duplicated engine results")
    _check_input_axes(_input(files, evidence, "matrix_path"), source, params, set(python))

    metrics = json.loads(_artifact(files, "consensus_metrics.json"), object_pairs_hook=_unique_object)
    for key in ("fdr_threshold", "log2fc_threshold"):
        if type(metrics[key]) not in (int, float) or metrics[key] != params[key]:
            raise ValueError("threshold mismatch")

    xs, ys = [], []
    py_count = r_count = both = hits = 0
    columns = ["baseMean", "log2FoldChange", "pvalue", "padj", "consensus_significant"]
    for gene, row in _gene_rows(_artifact(files, "consensus_de_results.csv"), columns):
        x, px, qx, mean = python.pop(gene)
        y, py, qy, _ = r.pop(gene)
        xs.append(x)
        ys.append(y)
        py_sig = qx < fdr and abs(x) >= lfc
        r_sig = qy < fdr and abs(y) >= lfc
        concordant = py_sig and r_sig and x * y > 0
        py_count += py_sig
        r_count += r_sig
        both += py_sig and r_sig
        hits += concordant
        expected = (mean, (x + y) / 2, max(px, py), max(qx, qy))
        for key, value in zip(columns[:-1], expected, strict=True):
            tolerance = 1e-15 if key == "log2FoldChange" else 0.0
            if not math.isfinite(value) or not math.isclose(float(row[key]), value, rel_tol=1e-12, abs_tol=tolerance):
                raise ValueError("consensus result mismatch")
        if row["consensus_significant"] != str(concordant):
            raise ValueError("consensus significance mismatch")
    if python:
        raise ValueError("missing consensus genes")

    counts = {
        "py_sig_count": py_count,
        "r_sig_count": r_count,
        "direction_conflicts_count": both - hits,
        "consensus_sig_count": hits,
    }
    union = py_count + r_count - both
    agreement = {
        "jaccard_index": both / union if union else None,
        "log2fc_pearson_r": statistics.correlation(xs, ys) if min(xs) != max(xs) and min(ys) != max(ys) else None,
    }
    # The stage writes four decimals. Governance retains the unrounded calculation.
    for source in (metrics, recorded):
        if source is None:
            continue
        for key, count in counts.items():
            if type(source[key]) is not int or source[key] != count:
                raise ValueError("count mismatch")
        for key, score in agreement.items():
            actual = source[key]
            if score is None and actual is None:
                continue
            if score is None or not math.isfinite(score) or type(actual) not in (int, float):
                raise ValueError("invalid agreement")
            if source is metrics and actual != round(score, 4):
                raise ValueError("rounded agreement mismatch")
            if source is recorded and not math.isclose(actual, score, rel_tol=1e-12, abs_tol=1e-15):
                raise ValueError("agreement mismatch")


def replay_dossier(path: Path) -> dict:
    """Report only the audited calculation, withholding all private row values."""
    try:
        files, metadata = _read_archive(path)
        evidence = metadata["reproducibility"]
        protocol = evidence.get("protocol_id")
        if protocol not in ("clinical_survival_cox_km", "dual_engine_consensus_deg"):
            return {"status": "unsupported"}
        if evidence["status"] != "complete" or evidence["missing"]:
            return {"status": "incomplete"}
        dual = protocol == "dual_engine_consensus_deg"
        pins = DUAL_SCRIPTS if dual else (("python", BASELINE_SCRIPT),)
        scripts = evidence["scripts"]
        if dual and len(scripts) != len(pins):
            raise ValueError("invalid stage count")
        for index, (language, digest) in enumerate(pins, 1):
            script = scripts[index - 1]
            suffix = "py" if language == "python" else "R"
            if (
                script["path"] != f"scripts/stage_{index:02d}.{suffix}"
                or script["language"] != language
                or script["ok"] is not True
                or script["sha256"] != sha256(files[script["path"]]).hexdigest()
            ):
                raise ValueError("script mismatch")
            if script["sha256"] != digest:
                return {"status": "unsupported"}

        params = evidence["parameters"]
        source = _input(files, evidence, "metadata_path")
        if dual:
            if params["matrix_path"] == params["metadata_path"]:
                raise ValueError("invalid contrast")
            _check_agreement(files, evidence, source, metadata["governance"].get("consensus_metrics"))
            return {"status": "verified", "scope": "dual_engine_consensus_deg/consensus_metrics.json"}
        _check_baseline(source, _artifact(files, "results/cohort_baseline_summary.csv"), params)
        return {"status": "verified", "scope": "clinical_survival_cox_km/cohort_baseline_summary.csv"}
    except (
        BadZipFile,
        EOFError,
        ArithmeticError,
        OSError,
        ValueError,
        LookupError,
        TypeError,
        AttributeError,
        RuntimeError,
        csv.Error,
        ZlibError,
    ):
        return {"status": "failed"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dossier", type=Path)
    result = replay_dossier(parser.parse_args().dossier)
    print(json.dumps(result))
    raise SystemExit(0 if result["status"] == "verified" else 1)

"""Offline verification of clinical baseline, Kaplan-Meier tables and dual-engine agreement.

Usage: python scripts/replay_dossier.py DOSSIER.zip
Checksums establish internal consistency. The caller supplies a trusted source for
the archive. Dual-engine replay checks BH and consensus consistency against the
supplied p-values and effects. It does not refit either statistical test.
No archived script is imported, extracted or executed.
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
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from pathlib import Path
from typing import NamedTuple
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as ZlibError

MAX_BYTES = 100 * 1024 * 1024
# Mirror the executor's labels here so the standalone verifier needs no service imports.
_EXECUTOR_LABELS = {
    "python": r"Python \d+\.\d+\.[\w.+-]+",
    "r": r"/(?:[\w.-]+/)*Rscript",
    "bash": r"/(?:[\w.-]+/)*bash",
}
# Review the calculation before changing these pins. Stage 1 includes count_inputs.py for bulk runs.
BASELINE_SCRIPT = "e509bb6e556ea2e0e1bbdd92142c5e2a1c1cb9085b4b6887ea691dd3d6a75746"
_COX = "a13227445aab4bafd04605c62e110a03104a29c63c66525bf7e2cbc1c6e9b413"
_R_TEST = "822dde9f5ef4cdf5a76bfe6b1ce4555acc946e9b9f3b65d85fe49db3baa3d451"
_CONSENSUS = "daac6b887767a9bafac9c873951720d9581bfb83a7f417eeb1ca3f188dab20f2"
# Each tuple is one reviewed release, including the original v3.1.1 scripts.
_CLINICAL_V311 = (
    "a66621d42460cef17ea2f57aff2f88bb4de8015cefe72fcac98148824d9bb249",
    "9553c47946743fe30c4f0e193d556ed579140bf7e6575b252fc2fe94f72f49e8",
)
_CLINICAL_SCRIPTS = {(BASELINE_SCRIPT, _COX), _CLINICAL_V311}
_DUAL_V311 = (
    "44cd0172672e904876f8b443d7d4468bda2fdc44fc9876fcfbb14e31a746cc60",
    "829210bcbbd6ffc8a2bce15b013161e42edd2eac38e0550dd9aba19bc0d8c21e",
    "daac6b887767a9bafac9c873951720d9581bfb83a7f417eeb1ca3f188dab20f2",
)
_DUAL_SCRIPTS = {
    ("53064b6b352e165d4e650b48a94a8b07edc47186f6e61c8d81a22c5f29b32ae1", _R_TEST, _CONSENSUS),
    _DUAL_V311,
}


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
        if (
            not isinstance(metadata[key], str)
            or not metadata[key].strip()
            or metadata[key] != lock[key]
            or metadata[key] != metadata["governance"]["report"][key]
        ):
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


def _csv_float(value: str) -> float:
    # Python accepts digit separators and Unicode digits that the table readers do not.
    if not value.isascii() or "_" in value:
        raise ValueError("invalid numeric field")
    return float(value)


def _clinical_decimal(token: str) -> Decimal:
    if not token.isascii() or "_" in token:
        raise ValueError("invalid numeric field")
    value = Decimal(token)
    if not value.is_finite():
        raise ValueError("nonfinite clinical value")
    return value


# Match pandas read_csv default missing tokens without requiring pandas for offline replay.
_MISSING_CLINICAL_VALUES = frozenset(
    "#N/A|#N/A N/A|#NA|-1.#IND|-1.#QNAN|-NaN|-nan|1.#IND|1.#QNAN|<NA>|N/A|NA|NULL|NaN|None|n/a|nan|null".split("|")
)
_MISSING_COUNT_LABELS = {"", "na", "nan", "null", "n/a"}


class _UnsupportedInference(Exception):
    """The original pandas column inference cannot be reproduced reliably."""


def _legacy_integer_columns(source: bytes, delimiter: str, columns: list[str]) -> set[str]:
    # v3.1.1 inferred whole columns, so e.g. "01" stays literal alongside "A".
    kinds = {name: set() for name in columns}
    reader = _rows(source, delimiter)
    # The pandas C parser can infer different types in separate low-memory chunks.
    chunk_size = 1
    while chunk_size * 2 < (1 << 20) // len(reader.fieldnames):
        chunk_size *= 2
    row_count = 0
    for row in reader:
        row_count += 1
        for name, seen in kinds.items():
            token = row[name]
            if not token or token in _MISSING_CLINICAL_VALUES:
                raise ValueError("missing clinical value")
            if re.fullmatch(r"[+-]?[0-9]{1,19}", token) and -(2**63) <= int(token) < 2**63:
                seen.add("integer")
            elif token.lower() in ("true", "false"):
                seen.add("boolean")
            else:
                try:
                    float(token)
                except ValueError:
                    seen.add("text")
                else:
                    seen.add("numeric")
    integers = set()
    for name, seen in kinds.items():
        if seen == {"integer"}:
            integers.add(name)
        elif not seen:
            raise ValueError("empty cohort")
        elif "text" not in seen or (len(seen) > 1 and row_count > chunk_size):
            raise _UnsupportedInference
    return integers


def _check_baseline(source: bytes, result: bytes, params: dict, manifest: dict, *, legacy: bool) -> None:
    time = params["time_col"] or "os_months"
    event = params["event_col"] or "os_event"
    arm = params["arm_col"] or "treatment_arm"
    groups = defaultdict(list)
    delimiter = "\t" if params["metadata_path"].lower().endswith(".tsv") else ","
    reader = _rows(source, delimiter)
    identifier = reader.fieldnames[0]
    patients = set()
    names = [name.strip() for name in params["covariates"].split(",")] if params["covariates"] else []
    columns = [identifier, time, event, arm, *names]
    if len(set(columns)) != len(columns) or "" in names:
        raise ValueError("invalid column mapping")
    covariates = {name: set() for name in names}
    integers = _legacy_integer_columns(source, delimiter, [identifier, arm, *names]) if legacy else set()
    for row in reader:
        if None in row or None in row.values() or any(row[col] in _MISSING_CLINICAL_VALUES for col in columns):
            raise ValueError("invalid row")
        for name in integers:
            row[name] = str(int(row[name]))
        if not row[identifier].strip() or row[identifier] in patients:
            raise ValueError("invalid patient identifier")
        patients.add(row[identifier])
        duration = _csv_float(row[time])
        observed = _clinical_decimal(row[event])
        if not row[arm].strip():
            raise ValueError("missing arm")
        if not math.isfinite(duration) or duration <= 0 or observed not in (0, 1):
            raise ValueError("unsupported clinical values")
        for name, distinct in covariates.items():
            if not row[name]:
                raise ValueError("missing covariate")
            if len(distinct) < 2:
                distinct.add(row[name])
        groups[row[arm]].append((duration, int(observed)))
    if len(groups) < 2 or not any(event for group in groups.values() for _, event in group):
        raise ValueError("invalid cohort")
    if "groups" in manifest:
        counts = {arm: len(rows) for arm, rows in groups.items()}
        if manifest["groups"] != counts or any(type(value) is not int for value in manifest["groups"].values()):
            raise ValueError("cohort groups mismatch")
    if "sample_count" in manifest and (
        type(manifest["sample_count"]) is not int or manifest["sample_count"] != len(patients)
    ):
        raise ValueError("cohort size mismatch")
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
        rate = _clinical_decimal(row["censoring_rate"])
        if (
            None in row
            or not row["n_patients"].isascii()
            or not row["n_patients"].isdecimal()
            or int(row["n_patients"]) != n
            or _clinical_decimal(row["events"]) != events
            or not math.isclose(_csv_float(row["median_followup"]), median, rel_tol=1e-12)
            or not 0 <= rate <= 1
            or not math.isclose(float(rate), 1 - events / n, rel_tol=1e-12, abs_tol=1e-15)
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


def _probability(token: str) -> float:
    value = _csv_float(token)
    if not 0 <= value <= 1 or (value in (0, 1) and Decimal(token) != value):
        raise ValueError("invalid probability")
    return value


def _check_bh(results: dict[str, _Result], fdr: float, *, r: bool, legacy: bool) -> None:
    n = len(results)
    adjusted = 1.0
    ordered = sorted(results.values(), key=lambda item: item.pvalue)
    for rank in range(n, 0, -1):
        result = ordered[rank - 1]
        p = result.pvalue
        # Preserve the operation order of v3.1.1 Python versus SciPy and R.
        adjusted = min(adjusted, p * n / rank if legacy else p * (n / rank))
        # Python writes round-trip floats. R write.csv rounds p and q separately
        # to 15 significant digits, each with up to 5e-15 relative error.
        if r and result.padj < p:
            raise ValueError("adjusted R probability below raw probability")
        if (result.padj < fdr) != (adjusted < fdr) or not math.isclose(
            result.padj, adjusted, rel_tol=1.1e-14 if r else 0.0
        ):
            raise ValueError("inconsistent BH adjustment")


def _engine(data: bytes, suffix: str) -> dict[str, _Result]:
    columns = ["log2FoldChange" + suffix, "pvalue" + suffix, "padj" + suffix]
    results = {}
    for gene, row in _gene_rows(data, columns if suffix else ["baseMean", *columns]):
        effect = _csv_float(row[columns[0]])
        pvalue, padj = (_probability(row[key]) for key in columns[1:])
        mean = None if suffix else _csv_float(row["baseMean"])
        if mean is not None and (not math.isfinite(mean) or mean < 0):
            raise ValueError("invalid mean")
        if not math.isfinite(effect):
            raise ValueError("invalid engine values")
        results[gene] = _Result(effect, pvalue, padj, mean)
    return results


def _check_input_axes(matrix: bytes, metadata: bytes, params: dict, genes: set[str]) -> None:
    condition = params["condition_col"]
    test, ref = params["test_level"], params["ref_level"]
    if not all(isinstance(key, str) and key.strip() for key in (condition, test, ref)) or test == ref:
        raise ValueError("invalid contrast")
    samples = {}
    donors = set()
    reader = _rows(metadata, "\t" if params["metadata_path"].lower().endswith(".tsv") else ",")
    if condition not in reader.fieldnames[1:]:
        raise ValueError("missing condition")
    for row in reader:
        sample = row[reader.fieldnames[0]]
        if None in row or None in row.values() or not sample.strip() or sample in samples:
            raise ValueError("invalid sample")
        samples[sample] = row[condition].strip()
        if samples[sample].lower() in _MISSING_COUNT_LABELS:
            raise ValueError("missing condition")
        if "donor_id" in reader.fieldnames[1:] and samples[sample] in (test, ref):
            donor = row["donor_id"].strip()
            if donor.lower() in _MISSING_COUNT_LABELS or donor in donors:
                raise ValueError("missing or repeated donor in contrast")
            donors.add(donor)
    if any(sum(value == level for value in samples.values()) < 2 for level in (test, ref)):
        raise ValueError("missing comparison samples")
    counts = _rows(matrix, "\t" if params["matrix_path"].lower().endswith(".tsv") else ",")
    columns = set(counts.fieldnames[1:])
    identifiers = set()
    samples_in_columns = columns == samples.keys()
    library_sizes = defaultdict(int)
    for row in counts:
        key = row[counts.fieldnames[0]]
        if None in row or None in row.values() or not key.strip() or key in identifiers:
            raise ValueError("invalid matrix row")
        identifiers.add(key)
        for column in counts.fieldnames[1:]:
            token = row[column]
            value = _csv_float(token)
            if value < 0 or not value.is_integer() or Decimal(token) != int(value):
                raise ValueError("invalid count")
            library_sizes[column if samples_in_columns else key] += int(value)
    if samples_in_columns and identifiers == samples.keys():
        raise ValueError("ambiguous sample axis")
    if not samples_in_columns:
        columns, identifiers = identifiers, columns
    if columns != samples.keys() or identifiers != genes:
        raise ValueError("matrix identifiers disagree with samples or results")
    if any(size >= 2**53 for size in library_sizes.values()):
        raise ValueError("library size outside exact normalization range")
    if any(library_sizes[sample] == 0 for sample, level in samples.items() if level in (test, ref)):
        raise ValueError("empty count library")


def _check_agreement(files: dict, evidence: dict, source: bytes, recorded: dict | None, *, legacy: bool) -> None:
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
    if python.keys() != r.keys():
        raise ValueError("unpaired engine results")
    _check_bh(python, fdr, r=False, legacy=legacy)
    _check_bh(r, fdr, r=True, legacy=False)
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
            actual = _probability(row[key]) if key in ("pvalue", "padj") else _csv_float(row[key])
            if key == "padj" and (actual < fdr) != (value < fdr):
                raise ValueError("consensus FDR mismatch")
            if not math.isfinite(value) or not math.isclose(actual, value, rel_tol=1e-12, abs_tol=tolerance):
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


def _km_rows(data: bytes, columns: list[str]):
    reader = _rows(data)
    if reader.fieldnames != columns:
        raise ValueError("invalid survival columns")
    for row in reader:
        if None in row or None in row.values() or not row["group"].strip():
            raise ValueError("invalid survival row")
        yield row


def _check_km(source: bytes, risk: bytes, medians: bytes) -> None:
    patients = set()
    counts = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for row in _km_rows(source, ["patient", "group", "time_months", "event"]):
        patient = row["patient"].strip()
        time = _csv_float(row["time_months"])
        if not patient or patient in patients or not math.isfinite(time) or time < 0 or row["event"] not in ("0", "1"):
            raise ValueError("invalid survival observation")
        patients.add(patient)
        counts[row["group"]][time][int(row["event"])] += 1
    if not patients:
        raise ValueError("empty cohort")

    expected = {}
    median = {}
    for group, times in counts.items():
        at_risk = sum(sum(pair) for pair in times.values())
        survival = 1.0
        median[group] = None
        for time, (censored, events) in sorted(times.items()):
            # Censoring at t removes patients only after all events at t.
            survival *= (at_risk - events) / at_risk
            expected[group, time] = (at_risk, events, censored, survival)
            if median[group] is None and (survival <= 0.5 or math.isclose(survival, 0.5, rel_tol=1e-14)):
                median[group] = time
            at_risk -= censored + events

    for row in _km_rows(risk, ["group", "time_months", "at_risk", "events", "censored", "survival"]):
        n, events, censored, survival = expected.pop((row["group"], _csv_float(row["time_months"])))
        probability = _csv_float(row["survival"])
        counts_in_row = (row["at_risk"], row["events"], row["censored"])
        if (
            not all(value.isascii() and value.isdecimal() for value in counts_in_row)
            or tuple(map(int, counts_in_row)) != (n, events, censored)
            or not 0 <= probability <= 1
            # Half a six-decimal unit plus binary roundoff at the tie (e.g. 3/128).
            or not math.isclose(probability, survival, rel_tol=0, abs_tol=5e-7 + 1e-15)
        ):
            raise ValueError("risk table mismatch")
    for row in _km_rows(medians, ["group", "median_survival_months"]):
        value = row["median_survival_months"]
        target = median.pop(row["group"])
        if target is None:
            if value != "":
                raise ValueError("median was not reached")
        elif _csv_float(value) != target:
            raise ValueError("median mismatch")
    if expected or median:
        raise ValueError("missing survival results")


def _check_chat_snapshots(metadata: dict, cohort: dict, tables: list[dict]) -> None:
    """Check redundant frozen references when present in the dossier."""
    context = metadata["input_context"]
    if "available_inputs" in context:
        registered = [item for item in context["available_inputs"] if item["id"] == cohort["id"]]
        if len(registered) != 1 or any(registered[0][key] != value for key, value in cohort.items()):
            raise ValueError("cohort registration mismatch")
    admission = (context.get("manifest") or {}).get("file_hashes", {})
    final = (metadata["governance"].get("manifest") or {}).get("file_hashes", {})
    for hashes in (admission, final):
        if "cohort.csv" in hashes and hashes["cohort.csv"] != cohort["sha256"]:
            raise ValueError("cohort manifest mismatch")
    for table in tables:
        name = Path(table["path"]).name
        if name in final and final[name] != table["sha256"]:
            raise ValueError("result manifest mismatch")


def _replay_chat(files: dict, metadata: dict) -> dict:
    governance = metadata["governance"]
    receipt = governance.get("chat_execution")
    evidence = metadata["reproducibility"]
    if (
        not receipt
        or evidence.get("status") != "complete"
        or evidence.get("missing") != []
        or receipt.get("missing") != []
    ):
        return {"status": "incomplete"}
    if any(receipt[key] != metadata[key] for key in ("run_id", "session_id")):
        raise ValueError("chat identity mismatch")
    if receipt.get("method") != "kaplan_meier/v1":
        return {"status": "unsupported"}
    if evidence.get("replay_missing", []) != [] or evidence.get("replay_status", "ready") != "ready":
        return {"status": "incomplete"}
    if "replay_status" in evidence and not evidence.get("replay_scope"):
        return {"status": "incomplete"}
    if "replay_scope" in evidence and evidence["replay_scope"] != receipt["method"]:
        raise ValueError("replay scope mismatch")
    if not receipt.get("parameters"):
        return {"status": "incomplete"}
    if receipt.get("parameters") != {"group": "group", "time": "time_months", "event": "event", "id": "patient"}:
        return {"status": "unsupported"}
    calls = receipt.get("calls")
    lock = json.loads(files["environment_lock.json"], object_pairs_hook=_unique_object)
    if "environment_stages" in receipt or "environment_stages" in lock:
        stages = receipt.get("environment_stages")
        if (
            not isinstance(stages, list)
            or not stages
            or any(
                not isinstance(stage, dict) or stage.get("missing") != [] or not stage.get("runtime")
                for stage in stages
            )
        ):
            return {"status": "incomplete"}
        if stages != lock.get("environment_stages"):
            raise ValueError("environment stages disagree with lock")
    if (
        not isinstance(calls, list)
        or not calls
        or not lock.get("chat_execution")
        or not receipt.get("inputs")
        or not receipt.get("outputs")
    ):
        return {"status": "incomplete"}
    environments = []
    for call in calls:
        if (
            not isinstance(call, dict)
            or not isinstance(call.get("action_id"), str)
            or not re.fullmatch(r"[\w.-]{1,128}", call["action_id"])
            or call.get("unverified_run_id")
            or not isinstance(call.get("environment"), str)
            or not call["environment"].strip()
            or not isinstance(call.get("language"), str)
            or call.get("language") not in _EXECUTOR_LABELS
            or not isinstance(call.get("code_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", call["code_sha256"])
            or type(call.get("ok")) is not bool
        ):
            return {"status": "incomplete"}
        if not re.fullmatch(_EXECUTOR_LABELS[call["language"]], call["environment"]):
            raise ValueError("execution environment mismatch")
        environments.append({key: call[key] for key in ("action_id", "environment")})
    if len({call["action_id"] for call in calls}) != len(calls) or environments != lock["chat_execution"]:
        raise ValueError("chat calls disagree with environment lock")
    if not calls[-1]["ok"]:
        return {"status": "incomplete"}
    for role, records in (("inputs", metadata["input_context"]["inputs"]), ("outputs", governance["artifacts"])):
        if any(not isinstance(item.get("id"), str) or not item["id"].strip() for item in receipt[role]):
            return {"status": "incomplete"}
        if receipt[role] != [{k: item[k] for k in ("id", "path", "size_bytes", "sha256")} for item in records]:
            raise ValueError("chat file reference mismatch")
    (record,) = receipt["inputs"]
    source = files.get("inputs/cohort.csv")
    if not source:
        return {"status": "incomplete"}
    if (
        record["path"] != "uploads/cohort.csv"
        or record["size_bytes"] != len(source)
        or record["sha256"] != sha256(source).hexdigest()
    ):
        raise ValueError("cohort mismatch")
    tables = []
    for name in ("km_risk.csv", "km_median_survival.csv"):
        matches = [item for item in receipt["outputs"] if Path(item["path"]).name == name]
        if len(matches) != 1 or not matches[0]["size_bytes"]:
            return {"status": "incomplete"}
        tables.append(matches[0])
    _check_chat_snapshots(metadata, record, tables)
    prefix = f".artifacts/{metadata['run_id']}/"
    _check_km(source, *(files["artifacts/" + table["path"].removeprefix(prefix)] for table in tables))
    return {
        "status": "verified",
        "scope": "kaplan_meier/v1",
        "verified": ["km_risk.csv", "km_median_survival.csv"],
        "not_checked": ["baseline", "model_fit", "generating_code"],
    }


def _check_protocol_manifest(metadata: dict) -> None:
    hashes = (metadata["governance"].get("manifest") or {}).get("file_hashes", {})
    if not hashes:
        return
    # Governance indexes by basename and writes selected inputs after outputs.
    outputs = metadata["governance"]["artifacts"]
    inputs = metadata["reproducibility"]["inputs"].values()
    recorded = {Path(item["path"]).name: item["sha256"] for item in [*outputs, *inputs]}
    for name, digest in recorded.items():
        if name in hashes and hashes[name] != digest:
            raise ValueError("protocol manifest mismatch")


def replay_dossier(path: Path) -> dict:
    """Report only the audited calculation, withholding all private row values."""
    try:
        files, metadata = _read_archive(path)
        evidence = metadata["reproducibility"]
        if evidence.get("source") == "chat":
            return _replay_chat(files, metadata)
        protocol = evidence.get("protocol_id")
        if protocol not in ("clinical_survival_cox_km", "dual_engine_consensus_deg"):
            return {"status": "unsupported"}
        if evidence["status"] != "complete" or evidence["missing"]:
            return {"status": "incomplete"}
        dual = protocol == "dual_engine_consensus_deg"
        languages = ("python", "r", "python") if dual else ("python", "python")
        scripts = evidence["scripts"]
        if len(scripts) != len(languages):
            raise ValueError("invalid stage count")
        for index, language in enumerate(languages, 1):
            script = scripts[index - 1]
            suffix = "py" if language == "python" else "R"
            if (
                script["path"] != f"scripts/stage_{index:02d}.{suffix}"
                or script["language"] != language
                or script["ok"] is not True
                or script["sha256"] != sha256(files[script["path"]]).hexdigest()
            ):
                raise ValueError("script mismatch")
        digests = tuple(script["sha256"] for script in scripts)
        if digests not in (_DUAL_SCRIPTS if dual else _CLINICAL_SCRIPTS):
            return {"status": "unsupported"}

        _check_protocol_manifest(metadata)
        params = evidence["parameters"]
        source = _input(files, evidence, "metadata_path")
        if dual:
            if params["matrix_path"] == params["metadata_path"]:
                raise ValueError("invalid contrast")
            _check_agreement(
                files, evidence, source, metadata["governance"].get("consensus_metrics"), legacy=digests == _DUAL_V311
            )
            return {
                "status": "verified",
                "scope": "dual_engine_consensus_deg/consensus_metrics.json",
                "verified": ["bh_consistency", "consensus_de_results.csv", "consensus_metrics.json"],
                "not_checked": ["engine_pvalues_from_counts", "engine_effects_from_counts"],
            }
        _check_baseline(
            source,
            _artifact(files, "results/cohort_baseline_summary.csv"),
            params,
            metadata["governance"].get("manifest", {}),
            legacy=digests == _CLINICAL_V311,
        )
        return {"status": "verified", "scope": "clinical_survival_cox_km/cohort_baseline_summary.csv"}
    except _UnsupportedInference:
        return {"status": "unsupported"}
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

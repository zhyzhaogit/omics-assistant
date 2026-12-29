import csv
import itertools
import math
import statistics

import pytest

from scripts import eval_domain
from scripts.benchmark_cases import cases

SUITE = cases()


def _rows(raw):
    return list(csv.DictReader(raw.decode().splitlines(), strict=True))


def test_suite_is_reproducible_and_only_supplies_input_csvs():
    assert SUITE == cases()
    assert len(SUITE) == len({case.name for case in SUITE}) == 12
    for case in SUITE:
        assert case.output.endswith(".csv") and case.output in case.prompt
        assert case.output not in case.files
        assert case.files
        for filename, data in case.files.items():
            assert filename.endswith(".csv") and filename in case.prompt
            assert _rows(data)
            assert case.reference not in data
            assert all(
                line not in data and line.decode() not in case.prompt for line in case.reference.splitlines()[1:]
            )


@pytest.mark.parametrize("case", SUITE, ids=lambda case: case.name)
def test_complete_reference_required(case):
    assert case.grade(case.reference)
    lines = case.reference.splitlines()
    for row in range(1, len(lines)):
        assert not case.grade(b"\n".join(lines[:row] + lines[row + 1 :]))
        assert not case.grade(b"\n".join([*lines, lines[row]]))
        cells = lines[row].split(b",")
        for i in range(len(cells)):
            changed = cells.copy()
            changed[i] = b"99999"
            assert not case.grade(b"\n".join([*lines[:row], b",".join(changed), *lines[row + 1 :]]))


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"\xff",
        b"\n",
        b'batch,n,rejected,mean\n"unterminated',
        b"batch,n,n,mean\nA,2,2,4",
        b"batch,rejected,n,mean\nA,2,2,4",
        b"batch,n,rejected,mean\nB,2,1,70",
        b"batch,n,rejected,mean\nA,2,4",
        b"batch,n,rejected,mean\nA,2,2,4,5",
        b"batch,n,rejected,mean\nA,2,2,",
    ],
)
def test_malformed_csv_fails_closed(bad):
    assert not SUITE[2].grade(bad + b"\nB,2,1,70\n")


@pytest.mark.parametrize("bad", [b"NaN", b"Inf", b"-Infinity", b"1e999999999999999999999", b"0_4", b""])
def test_invalid_number_in_otherwise_complete_result(bad):
    case = SUITE[2]
    assert not case.grade(case.reference.replace(b",4\n", b"," + bad + b"\n"))


def test_absolute_error_boundary_and_exact_counts():
    case = SUITE[2]
    assert case.grade(b"batch,n,rejected,mean\nA,2,2,4.000001\nB,2,1,7e1\n")
    assert not case.grade(case.reference.replace(b",70", b",70.000002"))
    assert not case.grade(case.reference.replace(b"A,2", b"A,2.0000001"))


def test_original_group_stats_accepts_either_sd_and_any_order():
    case = SUITE[0]
    rows, truth = eval_domain.group_stats_dataset()
    assert case.prompt == eval_domain.PROMPTS["group_stats"]
    assert case.files == {"measurements.csv": eval_domain.to_csv(rows).encode()}
    for sd in ("sd_pop", "sd_sample"):
        data = "group,mean,sd\n" + "".join(f"{k},{v['mean']:.2f},{v[sd]:.2f}\n" for k, v in reversed(truth.items()))
        assert case.grade(data.encode())
    assert not case.grade(case.reference.replace(b"10.278", b"10.288"))


def test_original_sales_requires_descending_totals():
    case = SUITE[1]
    rows, _ = eval_domain.filtered_aggregate_dataset()
    assert case.prompt == eval_domain.PROMPTS["filtered_aggregate"]
    assert case.files == {"sales.csv": eval_domain.to_csv(rows).encode()}
    header, *body = case.reference.splitlines()
    assert not case.grade(b"\n".join([header, *reversed(body)]))
    assert case.grade(case.reference.replace(b"3466.07", b"3466.11"))
    assert not case.grade(case.reference.replace(b"3466.07", b"3466.12"))


def test_normalized_contrast_from_uploaded_columns():
    case = SUITE[9]
    counts = _rows(case.files["counts.csv"])
    design = _rows(case.files["design.csv"])
    result = "feature,control,treated,log2fc\n"
    for row in sorted(counts, key=lambda r: r["feature"]):
        means = {}
        for arm in ("control", "treated"):
            samples = [r["sample"] for r in design if r["arm"] == arm]
            means[arm] = statistics.mean(int(row[s]) * 1000 / sum(int(r[s]) for r in counts) for s in samples)
        c, t = means["control"], means["treated"]
        result += f"{row['feature']},{c},{t},{math.log2((t + 1) / (c + 1))}\n"
    assert case.grade(result.encode())


def _bh(p):
    ordered = sorted(p.values())
    return {
        key: min(1, *(v * len(p) / rank for rank, v in enumerate(ordered, 1) if v >= value)) for key, value in p.items()
    }


def test_bh_pools_panels_including_ties_and_nonsignificant_rows():
    case = SUITE[10]
    p = {row["feature"]: float(row["p"]) for row in _rows(case.files["tests.csv"])}
    q = _bh(p)
    result = "feature,q,pass05\n" + "".join(f"{k},{q[k]},{int(round(q[k], 12) <= 0.05)}\n" for k in sorted(p))
    assert case.grade(result.encode())


def test_paired_exact_distribution_from_both_files():
    case = SUITE[11]
    pre = {r["id"]: r for r in _rows(case.files["pre.csv"])}
    post = _rows(case.files["post.csv"])
    means, p = {}, {}
    for feature in sorted(post[0].keys() - {"id"}):
        changes = [int(r[feature]) - int(pre[r["id"]][feature]) for r in post]
        means[feature] = statistics.mean(changes)
        sums = [sum(values) for values in itertools.product(*[(d, -d) for d in changes])]
        p[feature] = statistics.mean(abs(value) >= abs(sum(changes)) for value in sums)
    q = _bh(p)
    result = "feature,mean,p,q\n" + "".join(f"{k},{means[k]},{p[k]},{q[k]}\n" for k in p)
    assert case.grade(result.encode())

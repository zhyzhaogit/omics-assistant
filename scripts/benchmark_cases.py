"""Offline benchmark. Send only prompt and files to each arm. Keep reference local."""

import csv
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from scripts import eval_domain

_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _read(raw: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True))


@dataclass(frozen=True)
class Case:
    name: str
    prompt: str
    files: dict[str, bytes]
    output: str
    reference: bytes = field(repr=False)

    def grade(self, raw: bytes) -> bool:
        """First column is a unique text key. All remaining cells are numeric."""
        if not isinstance(raw, bytes):
            return False
        header, *expected = _read(self.reference)
        try:
            actual = _read(raw)
            if len(actual) != len(expected) + 1 or actual[0] != header:
                return False
            rows = actual[1:]
            if self.name == "group_stats":
                rows.sort()
            for row, target in zip(rows, expected, strict=True):
                if len(row) != len(header) or row[0] != target[0]:
                    return False
                for column, value, answer in zip(header[1:], row[1:], target[1:], strict=True):
                    if not _NUMBER.fullmatch(value):
                        return False
                    if not self._matches(column, Decimal(value), Decimal(answer)):
                        return False
        except (UnicodeError, csv.Error, InvalidOperation):
            return False
        return True

    def _matches(self, column: str, value: Decimal, answer: Decimal) -> bool:
        if column in {"n", "missing", "rejected", "pass05"}:
            return value == answer
        if self.name == "group_stats":
            tolerance = Decimal("0.01")
            if column == "sd":
                # Each original group has ten measurements. Both conventions are valid.
                population = answer * Decimal("0.9").sqrt()
                if population - tolerance < value < population + tolerance:
                    return True
            return answer - tolerance < value < answer + tolerance
        if self.name == "filtered_aggregate":
            return answer - Decimal("0.05") < value < answer + Decimal("0.05")
        return answer - Decimal("1e-6") <= value <= answer + Decimal("1e-6")


def _case(name: str, task: str, files: dict[str, str], answer: str) -> Case:
    output = f"{name}.csv"
    header, key = answer.splitlines()[0], answer.split(",", 1)[0]
    prompt = (
        f"{task} Save only {output} with exact header {header} and one row per {key}, "
        f"sorted by {key} ascending. Report counts exactly and other numbers within 0.000001 absolute error."
    )
    return Case(name, prompt, {path: data.encode() for path, data in files.items()}, output, answer.encode())


def cases() -> list[Case]:
    measurements, groups = eval_domain.group_stats_dataset()
    sales, totals = eval_domain.filtered_aggregate_dataset()
    return [
        Case(
            "group_stats",
            eval_domain.PROMPTS["group_stats"],
            {"measurements.csv": eval_domain.to_csv(measurements).encode()},
            "group_stats.csv",
            eval_domain.to_csv(
                [
                    {"group": key, "mean": stats["mean"], "sd": stats["sd_sample"]}
                    for key, stats in sorted(groups.items())
                ]
            ).encode(),
        ),
        Case(
            "filtered_aggregate",
            eval_domain.PROMPTS["filtered_aggregate"],
            {"sales.csv": eval_domain.to_csv(sales).encode()},
            "region_totals.csv",
            eval_domain.to_csv(
                [{"region": key, "total": totals[key]} for key in sorted(totals, key=totals.get, reverse=True)]
            ).encode(),
        ),
        _case(
            "batch_qc",
            "In readings.csv accept a row only if flag is OK and 0 <= value <= 100. "
            "For each batch report accepted count n, rejected count and mean of accepted values.",
            {"readings.csv": "batch,flag,value\nB,OK,100\nA,OK,0\nA,FAIL,7\nB,OK,101\nA,OK,8\nB,OK,40\nA,OK,-1\n"},
            "batch,n,rejected,mean\nA,2,2,4\nB,2,1,70\n",
        ),
        _case(
            "median_fill",
            "In values.csv treat empty cells and NA as missing. For each site replace missing values "
            "with the median of observed values (average the middle two for even sizes). "
            "Report the original missing count and the mean after replacement.",
            {"values.csv": "site,value\nY,NA\nX,2\nY,1\nX,\nY,4\nX,8\nY,13\nY,\n"},
            "site,missing,mean\nX,1,5\nY,2,5.2\n",
        ),
        _case(
            "weighted_stats",
            "In scores.csv use only positive weights. For each class report their sum w, "
            "weighted mean m=sum(weight*score)/w and population variance sum(weight*(score-m)^2)/w.",
            {"scores.csv": "class,score,weight\nB,3,2\nA,2,1\nB,9,1\nA,6,3\nB,7,-1\nA,99,0\n"},
            "class,w,m,variance\nA,4,5,3\nB,3,5,8\n",
        ),
        _case(
            "quartiles",
            "For each series in observations.csv compute q1 and q3 at p=0.25 and 0.75 by linear "
            "interpolation at zero-based index (size-1)*p in sorted values. Report iqr=q3-q1 "
            "and n, the count strictly outside [q1-1.5*iqr,q3+1.5*iqr].",
            {"observations.csv": "series,x\nB,9\nA,30\nB,1\nA,2\nB,3\nA,4\nB,5\nA,1\nB,4\nA,3\nB,7\n"},
            "series,q1,q3,iqr,n\nA,2,4,2,1\nB,3.25,6.5,3.25,0\n",
        ),
        _case(
            "standardize",
            "In samples.csv compute z=(x-group mean)/group sample standard deviation (divisor size-1) "
            "for every sample within its group. Set z to zero for constant groups.",
            {"samples.csv": "sample,group,x\ns4,B,7\ns1,A,1\ns5,B,7\ns3,A,5\ns2,A,2\n"},
            "sample,z\ns1,-0.800640769025\ns2,-0.32025630761\ns3,1.120897076636\ns4,0\ns5,0\n",
        ),
        _case(
            "linear_fit",
            "For each series in points.csv fit ordinary least squares y=intercept+slope*x with intercept. "
            "Report slope, intercept and r2=1-sum((y-fitted)^2)/sum((y-mean(y))^2).",
            {"points.csv": "series,x,y\nB,4,1\nA,0,1\nA,1,4\nB,1,6\nA,4,8\nB,0,8\nB,2,5\nA,2,3\n"},
            "series,slope,intercept,r2\nA,1.6,1.2,0.861538461538\nB,-1.714285714286,8,0.989010989011\n",
        ),
        _case(
            "paired_changes",
            "Inner join before.csv and after.csv by id. Within each arm from before.csv report "
            "complete pair count n, mean and sample standard deviation (divisor n-1) of after minus before.",
            {
                "before.csv": "id,arm,before\np1,A,3\np2,B,7\np3,A,4\np4,B,8\np5,A,10\np6,A,5\n",
                "after.csv": "id,after\np5,9\np4,11\np1,4\np7,88\np2,6\np3,7\n",
            },
            "arm,n,mean,sd\nA,3,1,2\nB,2,1,2.828427124746\n",
        ),
        _case(
            "normalized_contrast",
            "For each sample column in counts.csv divide each feature count by the column sum and multiply "
            "by 1000. Match columns to arms by sample in design.csv. For each feature report control and "
            "treated arithmetic means of normalized counts and log2fc=log2((treated+1)/(control+1)).",
            {
                "counts.csv": "feature,s3,s1,s4,s2\nf2,4,3,0,6\nf1,6,1,10,2\nf3,0,1,10,2\n",
                "design.csv": "sample,arm\ns1,control\ns4,treated\ns2,control\ns3,treated\n",
            },
            "feature,control,treated,log2fc\nf1,200,550,1.454856817392229\nf2,600,200,-1.580169489532257\nf3,200,250,0.3204918627718433\n",
        ),
        _case(
            "bh_all",
            "Pool all features across panels in tests.csv. Sort p ascending and use one-based ranks. "
            "For every feature report Benjamini-Hochberg q_i at rank i as the minimum over j>=i of min(1,m*p_j/j), "
            "where m counts all features, and integer pass05=1 if q<=0.05 else 0.",
            {"tests.csv": "feature,panel,p\nf6,Y,0.8\nf3,X,0.025\nf1,X,0.002\nf5,Y,0.3\nf4,X,0.2\nf2,Y,0.025\n"},
            "feature,q,pass05\nf1,0.012,1\nf2,0.05,1\nf3,0.05,1\nf4,0.3,0\nf5,0.36,0\nf6,0.8,0\n",
        ),
        _case(
            "paired_exact_bh",
            "Match pre.csv to post.csv by id. For each feature column compute the mean of paired differences "
            "d=post-pre. Enumerate all 2^5 independent sign assignments including repeats due to zeros. "
            "The exact two-sided p is the fraction with abs(sum(sign*d)) >= abs(sum(d)), without pseudocounts. "
            "Sort all feature p values ascending. Report every feature with mean, p and Benjamini-Hochberg "
            "q_i=min(1,min_{j>=i}(m*p_j/j)) using one-based ranks and m equal to the number of features.",
            {
                "pre.csv": "id,a,b,c,d\nu1,3,8,2,5\nu2,7,3,6,9\nu3,4,5,9,2\nu4,1,6,7,3\nu5,9,1,4,7\n",
                "post.csv": "id,a,b,c,d\nu4,5,10,3,1\nu2,9,1,4,8\nu5,14,6,9,7\nu1,4,9,3,6\nu3,7,8,12,4\n",
            },
            "feature,mean,p,q\na,3,0.0625,0.25\nb,2.2,0.1875,0.375\nc,0.6,0.8125,1\nd,0,1,1\n",
        ),
    ]

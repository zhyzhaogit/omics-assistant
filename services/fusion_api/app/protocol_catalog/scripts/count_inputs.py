"""Shared input checks embedded into the standalone executor stages."""

import csv
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd


def read_table(path):
    sep = "\t" if Path(path).suffix.lower() == ".tsv" else ","
    with open(path, encoding="utf-8-sig", newline="") as stream:
        header = next(csv.reader(stream, delimiter=sep), [])
    if len(header) < 2 or len(header) != len(set(header)) or any(not col.strip() for col in header[1:]):
        raise ValueError("Table requires distinct column identifiers")
    table = pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False)
    if not isinstance(table.index, pd.RangeIndex):
        raise ValueError("Data rows must match the table header")
    table = table.set_index(table.columns[0])
    if table.empty or not table.index.is_unique or (table.index.str.strip() == "").any():
        raise ValueError("Table requires distinct nonempty row identifiers")
    return table


def _parse_counts(column):
    numbers = pd.to_numeric(column)
    # A fractional token can round to an integer or underflow to zero in float64.
    if numbers.dtype.kind == "f":
        for token, value in zip(column, numbers, strict=True):
            if not np.isfinite(value) or not value.is_integer() or Decimal(token) != int(value):
                raise ValueError("Expected finite nonnegative integer counts")
    return numbers


def count_inputs(params):
    counts = read_table(params["matrix_path"])
    meta = read_table(params["metadata_path"])
    samples = set(meta.index)
    if set(counts.index) == samples:
        if set(counts.columns) == samples:
            raise ValueError("Both matrix axes match the sample IDs; provide unambiguous gene and sample IDs")
        counts = counts.T
    if set(counts.columns) != samples:
        raise ValueError("Count matrix and metadata identifiers must match exactly")
    counts = counts.apply(_parse_counts)
    values = counts.to_numpy()
    if not np.isfinite(values).all() or (values < 0).any() or (values % 1 != 0).any():
        raise ValueError("Expected finite nonnegative integer counts")
    # R and the normalization steps use doubles. Check before an integer
    # column sum can wrap around to a plausible positive library size.
    if (values.sum(axis=0, dtype=np.float64) >= 2**53).any():
        raise ValueError("Library size exceeds the exact integer range for normalization")
    meta = meta.loc[counts.columns].copy()
    condition = params["condition_col"]
    if condition not in meta or meta[condition].str.strip().str.lower().isin({"", "na", "nan", "null", "n/a"}).any():
        raise ValueError("Missing condition labels")
    meta[condition] = meta[condition].str.strip()
    return counts, meta

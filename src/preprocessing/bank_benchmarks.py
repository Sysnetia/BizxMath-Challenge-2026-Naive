"""Aggregate already calculated bank indicators for the BIZMATH sample."""

import argparse
import csv
import json
import math
import os
import re
from collections import defaultdict
from pathlib import Path
from statistics import fmean, median
from tempfile import NamedTemporaryFile
from typing import NamedTuple


BANKS = tuple(sorted(
    "VCB CTG BID TCB VPB MBB ACB HDB SHB STB VIB TPB MSB LPB SSB OCB "
    "NAB EIB NVB ABB BAB VBB VAB KLB PGB BVB SGB".split()
))

# Each weight must be the denominator of the supplied bank's percentage.
DENOMINATORS = {
    "NIM": "average_interest_earning_assets",
    "CASA": "customer_deposits_end",
    "NPL": "gross_customer_loans_end",
    "ROA": "average_total_assets",
    "ROE": "average_total_equity",
    "CIR": "operating_income",
    "CAR": "risk_weighted_assets",
    "CREDIT_GROWTH": "gross_customer_loans_base",
    "DEPOSIT_GROWTH": "customer_deposits_base",
}

KEY = ("indicator_code", "period", "basis", "statement_scope", "definition_id")
REQUIRED = (*KEY, "bank", "value_pct", "input_ref", "usage_status")
OUTPUT = (*KEY, "dataset_scope", "frequency", "unit", "method", "value",
          "validation_status", "n_valid", "target_count", "sample_banks", "input_refs")


class BankValue(NamedTuple):
    bank: str
    value: float
    weight: float | None
    input_ref: str


def _basis_options(metric, annual):
    if metric in {"NPL", "CASA", "CAR"}:
        return {"end"}
    if metric.endswith("_GROWTH"):
        return {"yoy"} if annual else {"yoy", "ytd"}
    if annual:
        return {"fy"}
    if metric == "CIR":
        return {"quarter", "ytd", "ttm"}
    return {"quarter_annualized", "ytd_annualized", "ttm"}


def _number(value, column):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{column} must be finite")
    return number


def _parse(row, local_research=False):
    for field in REQUIRED:
        if field not in row or (field != "value_pct" and not str(row[field] or "").strip()):
            raise ValueError(f"missing {field}")
    bank = row["bank"]
    metric = row["indicator_code"]
    if bank not in BANKS or metric not in DENOMINATORS:
        raise ValueError(f"unknown bank or indicator: {bank}, {metric}")
    if row["usage_status"] != "commercial_derivatives_cleared" and not (local_research and row["usage_status"] == "local_research_only"):
        raise ValueError("commercial derivative and publication rights must be cleared upstream")
    period = row["period"]
    if not re.fullmatch(r"[0-9]{4}(?:-Q[1-4])?", period):
        raise ValueError(f"invalid period: {period}")
    if row["basis"] not in _basis_options(metric, len(period) == 4):
        raise ValueError(f"invalid basis for {metric} in {period}: {row['basis']}")
    if row["statement_scope"] not in {"standalone", "consolidated"}:
        raise ValueError("invalid statement_scope")

    key = tuple(row[field] for field in KEY)
    if row["value_pct"] in ("", None):
        return key, bank, None
    value = _number(row["value_pct"], "value_pct")
    if metric in {"NPL", "CASA"} and not 0 <= value <= 100:
        raise ValueError(f"{metric} outside [0, 100]")
    if metric.endswith("_GROWTH") and value < -100:
        raise ValueError(f"{metric} below -100%")
    weight = None
    if row.get("denominator_vnd_bn") not in ("", None):
        if row.get("denominator_type") != DENOMINATORS[metric]:
            raise ValueError(f"expected denominator_type {DENOMINATORS[metric]}")
        weight = _number(row["denominator_vnd_bn"], "denominator_vnd_bn")
        if weight == 0 or (weight < 0 and metric not in {"CIR", "ROE"}):
            raise ValueError(f"invalid denominator for {metric}")
    return key, bank, BankValue(bank, value, weight, row["input_ref"])


def aggregate_benchmarks(rows, *, local_research=False):
    """Return long-format sample benchmarks. Input schema is in docs/bank_benchmarks.md."""
    groups = defaultdict(list)
    seen = set()
    for line, row in enumerate(rows, start=2):
        try:
            key, bank, entry = _parse(row, local_research)
            if (key, bank) in seen:
                raise ValueError(f"duplicate bank observation for {bank}, {key}")
            seen.add((key, bank))
            if entry is not None:
                groups[key].append(entry)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"input row {line}: {exc}") from exc

    results = []
    for key, banks in sorted(groups.items()):
        banks.sort(key=lambda item: item.bank)
        values = [item.value for item in banks]
        methods = [("mean", banks, fmean(values)), ("median", banks, median(values))]
        weighted = [item for item in banks if item.weight is not None and item.weight > 0]
        if weighted:
            weighted_value = math.fsum(item.value * item.weight for item in weighted)
            total_weight = math.fsum(item.weight for item in weighted)
            methods.append(("denominator_weighted_mean", weighted, weighted_value / total_weight))
        for method, sample, value in methods:
            results.append({
                **dict(zip(KEY, key)),
                "dataset_scope": "bizmath_bank_sample",
                "frequency": "A" if len(key[1]) == 4 else "Q",
                "unit": "%",
                "method": method,
                "value": value,
                "validation_status": "validated_local" if local_research else "validated",
                "n_valid": len(sample),
                "target_count": len(BANKS),
                "sample_banks": [item.bank for item in sample],
                "input_refs": {item.bank: item.input_ref for item in sample},
            })
    return results


def write_benchmarks(input_path, output_path):
    """Read a bank snapshot and atomically replace its derived CSV."""
    source, target = Path(input_path), Path(output_path)
    if source.resolve() == target.resolve():
        raise ValueError("input and output paths must differ")
    with source.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        missing = set(REQUIRED).difference(reader.fieldnames or ())
        if missing:
            raise ValueError(f"missing columns: {', '.join(sorted(missing))}")
        results = aggregate_benchmarks(reader)
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=target.parent,
                            delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        with tmp_path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=OUTPUT)
            writer.writeheader()
            for row in results:
                writer.writerow({
                    **row, "sample_banks": json.dumps(row["sample_banks"]),
                    "input_refs": json.dumps(row["input_refs"], ensure_ascii=False),
                })
        os.replace(tmp_path, target)
    finally:
        tmp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("output_csv", type=Path)
    args = parser.parse_args()
    write_benchmarks(args.input_csv, args.output_csv)

"""Import structured BIZMATH Drive deliveries into PostgreSQL or a local preview."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
from contextlib import ExitStack, closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
DRIVE_IDS = {
    "market.csv": "1ACMIouMSN5Uvus14W43PbpNdb9byIBOv",
    "financials.zip": "12Zv3THLpGTSZMKwd11pI2y-GC816lIV_",
    "valuations.zip": "1qelsS1hdyzFBfu-0Ykm83Pjdx77f7MKy",
}
DATASETS = (
    ("market_daily", "market.csv", "", "symbol date"),
    ("financials_annual", "financials.zip", "financials_clean.csv", "symbol fiscal_year"),
    ("bank_ratios_annual", "financials.zip", "annual_ratios.csv", "symbol fiscal_year"),
    ("valuation_daily", "valuations.zip", "data/chart_daily.csv", "cutoff_date symbol price_date"),
    ("valuation_windows", "valuations.zip", "data/chart_windows.csv", "cutoff_date symbol metric window_years"),
    ("valuation_screener", "valuations.zip", "data/screener.csv", "cutoff_date symbol"),
    ("valuation_group_benchmarks", "valuations.zip", "data/group_benchmarks.csv", "cutoff_date metric"),
    ("valuation_group_members", "valuations.zip", "data/group_members.csv", "cutoff_date metric symbol"),
    ("valuation_symbol_coverage", "valuations.zip", "data/symbol_coverage.csv", "symbol metric"),
    ("valuation_field_coverage", "valuations.zip", "data/field_coverage.csv", "dataset field"),
    ("valuation_publication_checks", "valuations.zip", "data/publication_checks.csv", "cutoff_date symbol price_date"),
)
FIELD_TYPES = {
    "TEXT": """
        symbol source_price nim_reported_source price_source trade_price_source price_basis
        close_basis publication_source report_url valuation_financial_source share_basis_source
        share_basis_method eps_split_sources valuation_period_status pb_missing_reason
        pe_missing_reason market_cap_method metric coverage_status eligible_symbols exclusion_reason
        dataset field price_status financial_status data_status related_valuation_status
    """,
    "DATE": """
        date price_date cutoff_date publication_date eps_basis_date fiscal_start_session window_start
        first_valid_session last_valid_session first_price_session last_price_session transition_session
    """,
    "BOOLEAN": """
        ohlc_valid window_available eligible pb_eligible pe_eligible pb_below_median pe_below_median
        pb_discount_ge_20pct pb_discount_ge_40pct pe_discount_ge_20pct pe_discount_ge_40pct
    """,
    "BIGINT": """
        fiscal_year valuation_fiscal_year financial_fiscal_year window_years volume registered_shares
        fiscal_end_shares outstanding_shares valid_sessions price_sessions eligible_count all_price_sessions
        all_valid_sessions filled rows pb_rank pe_rank
    """,
    "NUMERIC": """
        open high low close market_cap_vnd market_cap_billion_vnd assets deposits loans equity nii opex pat
        toi ppop pbt fees provision casa npl close_input market_cap_input_vnd_label close_input_scaled_vnd
        unadjusted_close_vnd cafef_adjusted_close_vnd close_vnd common_equity_million eps_as_published_vnd
        eps_split_factor bvps_split_factor bvps_basis_shares bvps_vnd eps_annual_vnd pb pe
        market_cap_registered_proxy_vnd current_multiple historical_min historical_max historical_median
        group_median multiple
    """,
}
TYPES = {field: kind for kind, fields in FIELD_TYPES.items() for field in fields.split()}


def sql_identifier(name):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError(f"Invalid SQL identifier: {name}")
    return f'"{name}"'


def convert(value, kind):
    if value == "":
        return None
    if kind in {"NUMERIC", "BIGINT"}:
        number = Decimal(value)
        if not number.is_finite():
            raise ValueError(f"Non-finite number: {value}")
        if kind == "NUMERIC":
            return number
        if number != number.to_integral_value():
            raise ValueError(f"Expected an integer: {value}")
        return int(number)
    if kind == "DATE":
        return date.fromisoformat(value)
    if kind == "BOOLEAN":
        return {"true": True, "false": False}[value.lower()]
    return value


def load_dataset(connection, placeholder, table, content, keys, banks):
    source = io.StringIO(content.decode("utf-8-sig"), newline="")
    reader = csv.DictReader(source)
    fields = reader.fieldnames
    if not fields or len(set(fields)) != len(fields) or not set(keys) <= set(fields):
        raise ValueError(f"Invalid header or missing key in {table}")
    kinds = [TYPES[field] if not field.endswith("_pct") else "NUMERIC" for field in fields]
    names = ", ".join(map(sql_identifier, fields))
    columns = ", ".join(f"{sql_identifier(field)} {kind}" for field, kind in zip(fields, kinds))
    primary_key = ", ".join(map(sql_identifier, keys))
    parameters = ", ".join([placeholder] * len(fields))
    connection.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns}, PRIMARY KEY ({primary_key}))")
    connection.execute(f"DELETE FROM {table}")
    query = f"INSERT INTO {table} ({names}) VALUES ({parameters})"
    batch = []
    count = 0
    with closing(connection.cursor()) as cursor:
        for row in reader:
            try:
                if None in row or None in row.values() or any(not row[key] for key in keys):
                    raise ValueError("Incomplete row or empty primary key")
                if "symbol" in row and row["symbol"] not in banks:
                    raise ValueError(f"Unexpected ticker: {row['symbol']}")
                batch.append(tuple(convert(row[field], kind) for field, kind in zip(fields, kinds)))
            except (ArithmeticError, KeyError, ValueError) as error:
                raise ValueError(f"{table}, CSV line {reader.line_num}: {error}") from error
            if len(batch) == 2_000:
                cursor.executemany(query, batch)
                count += len(batch)
                batch.clear()
        cursor.executemany(query, batch)
        count += len(batch)
    if not count:
        raise ValueError(f"Empty dataset: {table}")
    return count


def import_delivery(connection, input_dir, postgres):
    placeholder = "%s" if postgres else "?"
    schema = "bizmath_drive." if postgres else ""
    manifest = f"{schema}source_manifest"
    banks = set(json.loads((ROOT / "data/metadata/banks.json").read_text("utf-8"))["banks"])
    counts = {}
    with ExitStack() as stack:
        payloads = {name: (input_dir / name).read_bytes() for name in DRIVE_IDS}
        hashes = {name: hashlib.sha256(payload).hexdigest() for name, payload in payloads.items()}
        archives = {
            name: stack.enter_context(ZipFile(io.BytesIO(payload)))
            for name, payload in payloads.items() if name.endswith(".zip")
        }
        valuation = archives["valuations.zip"]
        for member in ("financials_clean.csv", "annual_ratios.csv"):
            if archives["financials.zip"].read(member) != valuation.read(f"data/{member}"):
                raise ValueError(f"Financial and valuation bundles disagree on {member}")
        market_input_hash = next(
            line.split()[0] for line in valuation.read("input_sha256.txt").decode("utf-8").splitlines()
            if line.strip().endswith(".csv")
        )

        with connection:
            if postgres:
                connection.execute("SELECT pg_advisory_xact_lock(hashtext('bizmath_drive'))")
                connection.execute("CREATE SCHEMA IF NOT EXISTS bizmath_drive")
            else:
                connection.execute("BEGIN IMMEDIATE")
            connection.execute(f"""
                CREATE TABLE IF NOT EXISTS {manifest} (
                    dataset TEXT PRIMARY KEY,
                    drive_file_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    archive_member TEXT,
                    file_sha256 TEXT NOT NULL,
                    csv_sha256 TEXT NOT NULL,
                    valuation_market_input_sha256 TEXT,
                    row_count BIGINT NOT NULL
                )
            """)
            connection.execute(f"DELETE FROM {manifest}")
            parameters = ", ".join([placeholder] * 8)
            manifest_insert = f"INSERT INTO {manifest} VALUES ({parameters})"
            for name, filename, member, keys in DATASETS:
                content = archives[filename].read(member) if member else payloads[filename]
                table = f"{schema}{sql_identifier(name)}"
                counts[name] = load_dataset(connection, placeholder, table, content, keys.split(), banks)
                connection.execute(manifest_insert, (
                    name, DRIVE_IDS[filename], filename, member or None, hashes[filename],
                    hashlib.sha256(content).hexdigest(),
                    market_input_hash if filename == "valuations.zip" else None, counts[name],
                ))
    return {
        "rows": counts,
        "market_sha256": hashes["market.csv"],
        "valuation_expected_market_sha256": market_input_hash,
        "market_matches_valuation_input": hashes["market.csv"] == market_input_hash,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--sqlite", type=Path)
    target.add_argument("--postgres", action="store_true", help="Use BIZMATH_DATABASE_URL")
    args = parser.parse_args()
    if args.postgres:
        dsn = os.environ.get("BIZMATH_DATABASE_URL")
        if not dsn:
            parser.error("Set BIZMATH_DATABASE_URL before using --postgres")
        import psycopg

        with closing(psycopg.connect(dsn)) as connection:
            result = import_delivery(connection, args.input_dir, postgres=True)
    else:
        sqlite3.register_adapter(Decimal, str)
        sqlite3.register_adapter(date, date.isoformat)
        with closing(sqlite3.connect(args.sqlite)) as connection:
            result = import_delivery(connection, args.input_dir, postgres=False)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()


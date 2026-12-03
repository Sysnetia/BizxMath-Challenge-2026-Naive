"""Verify publication against local original responses and pages, or compare two independently built stores."""

import argparse
import csv
import hashlib
import json
import shutil
import tempfile
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import norges_fx, report_parser, wdi
from .macro_collector import DATA, indicator_catalog, read_observations


def read_csv(path):
    with path.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def rebuild_from_originals(data):
    """Check completeness from full native windows and freshly parsed original PDFs, offline."""
    from . import api_history, report_archive

    class LocalArchive:
        def __init__(self, path):
            self.path = path
            self.index = json.loads((path / "requests.json").read_bytes())

        def get(self, url, **kwargs):
            return api_history.stored(self, url)

    data = Path(data)
    raw = data / "raw/macro"
    state = json.loads((raw / "series_state.json").read_bytes())
    as_of = max(proof["checked_at"] for entry in state.values()
                for key in ("history_extent", "last_incremental") if (proof := entry.get(key)))
    engine = api_history.History(LocalArchive(raw), date.fromisoformat(as_of),
                                 discovery=LocalArchive(raw / "availability"))
    stored_rows = defaultdict(dict)
    for r in read_observations(data):
        stored_rows[r["code"]][r["period"]] = Decimal(r["value"])
    compared = 0
    bounded_engines = {}
    retained = {}
    for code, values in stored_rows.items():
        extent = state[code].get("history_extent", {})
        if extent.get("status") != "COMPLETE":
            continue
        floor = extent.get("collection_start_year")
        spec = indicator_catalog()[code]
        if floor and floor not in bounded_engines:
            bounded_engines[floor] = api_history.History(engine.archive, engine.today,
                                                        discovery=engine.discovery, start_year=floor)
        batches, _ = bounded_engines.get(floor, engine).collect(spec, True)
        actual = {r[0]:Decimal(r[1]) for batch in batches.values() for r in batch if r[1] is not None}
        if floor:
            # Archived values outside the acquisition window keep their original vintage.
            for period in values.keys() - actual.keys():
                if int(period[:4]) < floor or ("lag" in spec and
                        int(wdi.previous_period(period, spec["frequency"], spec["lag"])[:4]) < floor):
                    retained[code, period] = values[period]
            values = {p:v for p,v in values.items() if (code,p) not in retained}
        if actual != values:
            raise ValueError(f"Full API replay differs for {code}")
        compared += len(actual)
    if retained:
        verified, _ = check(data)
        if any(verified[k][0] != v for k,v in retained.items()):
            raise ValueError("Archived observation differs from the original cited input")
        compared += len(retained)
    docs = defaultdict(list)
    for r in read_csv(data / "metadata/document_catalog.csv"):
        docs[r["document_id"]].append(r)
    for editions in docs.values():
        editions.sort(key=lambda e: int(e["version"]))
    with tempfile.TemporaryDirectory(prefix="bizmath-pdf-replay-") as tmp:
        work = Path(tmp)
        shutil.copytree(data / "raw/reports/objects", work / "raw/reports/objects")
        _, errors = report_archive.extract_reports(work, docs)
        if errors:
            raise ValueError(f"Report replay errors: {sorted(errors)}")
        for rel in ("processed/report_extracted_facts.csv","metadata/report_review_queue.csv"):
            if (work / rel).read_bytes() != (data / rel).read_bytes():
                raise ValueError(f"Rebuilt table differs: {rel}")
    return {"api_observations":compared, "pdf_observations":len(read_csv(data / "processed/report_extracted_facts.csv"))}


def check(data, *, verify_queue=True, api=True, reports=True):
    observations = {}
    counts = Counter()

    def record(row, signature):
        key = (row["code"], row["period"])
        if key in observations or row["validation_status"] != "validated":
            raise ValueError(f"Duplicate or unvalidated observation: {key}")
        observations[key] = (Decimal(row["value"]), row["frequency"], row["scope"], row["unit"], *signature)
        counts[row["extraction_method"]] += 1

    if api:
        check_api(data, record)
    if reports:
        check_reports(data, record, verify_queue)
    return observations, counts


def check_api(data, record):
    specs = indicator_catalog()
    index = json.loads((data / "raw/macro/requests.json").read_text("utf8"))
    originals = {}
    for r in read_observations(data):
        spec = specs[r["code"]]
        cross = spec.get("extraction_method") == "api_cross_rate"
        periods = [r["period"]]
        if "lag" in spec:
            periods.append(wdi.previous_period(r["period"], r["frequency"], spec["lag"]))
        series = spec.get("input_series_id", spec["series_id"])
        inputs = {}
        retrieved = []
        urls, digests = r["source_url"].split(), r["raw_sha256"].split()
        if not urls or len(urls) != len(digests) or not r["retrieved_at"]:
            raise ValueError(f"Missing raw reference: {r['code']}")
        if cross and len(urls) != 1:
            raise ValueError("Expected both FX legs in one SDMX response")
        for url, digest in zip(urls, digests):
            entry = index[url]
            versions = [v for v in [entry, *entry.get("history", [])] if v["sha256"] == digest]
            if not url.startswith(spec["endpoint"] + "&") or not versions:
                raise ValueError(f"Source index mismatch: {url}")
            retrieved.extend(v["retrieved_at"] for v in versions)
            if digest not in originals:
                payload = (data / "raw/macro/objects" / digest).read_bytes()
                if hashlib.sha256(payload).hexdigest() != digest:
                    raise ValueError(f"Raw checksum mismatch: {digest}")
                if cross:
                    originals[digest] = ("EXR", norges_fx.quotes(payload))
                else:
                    meta, body = json.loads(payload, parse_float=Decimal)
                    originals[digest] = (meta["sourceid"], {
                        (v["indicator"]["id"], v["date"].replace("Q", "-Q").replace("M", "-")): v["value"]
                        for v in body if v["countryiso3code"] in ("", "VNM") and v["country"]["id"] in ("VN", "VNM")})
            database, values = originals[digest]
            if database != ("EXR" if cross else spec["database_id"]):
                raise ValueError("Wrong source database")
            if not cross:
                inputs.update(values)
        if cross:
            value, reference = norges_fx.observation(r["period"], values[r["period"]])
            method, version = "api_cross_rate", norges_fx.PARSER_VERSION
        else:
            value = Decimal(inputs[series, periods[0]])
            if len(periods) == 2:
                value = ((value / Decimal(inputs[series, periods[1]]) - 1) * 100).quantize(Decimal("0.000001"))
            reference = f"country=VNM;indicator={series};period={','.join(periods)};field=value"
            method, version = ("api_growth" if "lag" in spec else "api_json"), wdi.PARSER_VERSION
        if (value != Decimal(r["value"]) or r["parser_version"] != version
                or r["retrieved_at"] not in retrieved
                or any(r[k] != spec[k] for k in ("series_id", "unit", "scope", "source", "frequency"))
                or r["extraction_method"] != method or r["field_reference"] != reference):
            raise ValueError(f"API value or lineage mismatch: {r['code']} {r['period']}")
        record(r, (series, r["field_reference"]))


def check_reports(data, record, verify_queue):
    catalog = data / "metadata/document_catalog.csv"
    docs = read_csv(catalog) if verify_queue or catalog.is_file() else []
    latest = {}
    for row in docs:
        if row["document_id"] not in latest or int(row["version"]) > int(latest[row["document_id"]]["version"]):
            latest[row["document_id"]] = row
    candidates = []
    for r in latest.values():
        if r["download_status"] != "archived":
            continue
        if r["report_type"] == "statistical_yearbook":
            from . import nso_yearbook
            if not nso_yearbook.cleared_document(r):
                continue
        elif r["rights_status"] != "commercial_cc_by":
            continue
        pages, _, digest = report_parser.convert(data, r, write_cache=False)
        if r["converted_sha256"] != digest:
            raise ValueError(f"Conversion mismatch: {r['document_id']}")
        for page in pages:
            candidates.extend(report_parser.page_candidates(page["text"], page["page"], r))
    facts, held = report_parser.resolve(candidates)
    extracted = data / "processed/report_extracted_facts.csv"
    actual = read_csv(extracted) if verify_queue or extracted.is_file() else []
    def canonical(rows):
        return sorted(tuple(sorted((k, str(v)) for k, v in row.items())) for row in rows)
    if (canonical(actual) != canonical(facts) or verify_queue and
            canonical(read_csv(data / "metadata/report_review_queue.csv")) != canonical(held)):
        raise ValueError("Published facts or review queue differ from the source pages")
    for r in actual:
        if not r["retrieved_at"] or not r["evidence"]:
            raise ValueError("Missing report evidence")
        record(r, (r["sha256"], r["page"], r["source_status"], r["evidence"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--rebuild", action="store_true", help="Offline full-window and clean-room PDF replay")
    parser.add_argument("--published-snapshot", action="store_true",
                        help="Verify released observations and source pages without the local review queue")
    args = parser.parse_args()
    if args.published_snapshot and args.rebuild:
        parser.error("--rebuild requires the complete local evidence archive")
    rows, counts = check(args.data_dir, verify_queue=not args.published_snapshot)
    if args.compare and rows != check(args.compare, verify_queue=not args.published_snapshot)[0]:
        raise ValueError("Stores differ in economic values, keys, source fields or page evidence")
    from .sustainability import published_runtime, verify_partition

    def partition_counts(data):
        if args.published_snapshot:
            runtime = published_runtime(read_csv(data / "metadata/series_freshness.csv"))
            return verify_partition(data, runtime=runtime, verify_telemetry=True)
        return verify_partition(data)

    partition = partition_counts(args.data_dir)
    if args.compare and partition != partition_counts(args.compare):
        raise ValueError("MVP and supporting partition counts differ")
    if args.rebuild:
        print(json.dumps({"rebuilt":rebuild_from_originals(args.data_dir)}))
    print(json.dumps({"observations": len(rows), "series": len({k[0] for k in rows}),
                      "partition": partition, "methods": counts, "equivalent_stores": bool(args.compare)}))


if __name__ == "__main__":
    main()

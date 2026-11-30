"""Describe the verified extent of each inventory item without inferring missing releases."""
import hashlib
import json
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from . import norges_fx
from .macro_collector import indicator_catalog, save_csv
from .sustainability import read_csv


def load(path, default):
    return json.loads(path.read_bytes()) if path.is_file() else default


def periods(first, last, frequency):
    """Only homogeneous regular calendars, between inclusive, established endpoints."""
    if frequency == "A":
        return [str(y) for y in range(int(first), int(last) + 1)]
    per_year = {"M": 12, "Q": 4}[frequency]
    def position(p):
        return int(p[:4]) * per_year + int(p.split("-")[1].lstrip("Q")) - 1
    result = []
    for i in range(position(first), position(last) + 1):
        year, offset = divmod(i, per_year)
        result.append(f"{year}-Q{offset+1}" if frequency == "Q" else f"{year}-{offset+1:02}")
    return result


def api_changes(data, specs):
    """Count native keys with value changes seen in separate dated local API captures."""
    requests = load(data / "raw/macro/requests.json", {})
    endpoints = {s["endpoint"]: s for s in specs.values() if not s.get("parent_code")}
    history = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    payloads = {}
    for url, head in requests.items():
        endpoint = next((key for key in endpoints if url.startswith(key + "&")), None)
        if not endpoint:
            continue
        spec = endpoints[endpoint]
        for version in (head, *head.get("history", [])):
            stamp, digest = version.get("retrieved_at"), version["sha256"]
            if not stamp:
                continue
            if digest not in payloads:
                path = data / "raw/macro/objects" / digest
                if not path.is_file():
                    continue  # A data-only checkout has no archived vintages to compare.
                b = path.read_bytes()
                if hashlib.sha256(b).hexdigest() != digest:
                    raise ValueError("Historical response checksum differs from its receipt")
                try:
                    if spec.get("extraction_method") == "api_cross_rate":
                        vals = {p: norges_fx.observation(p, pair)[0] for p, pair in norges_fx.quotes(b).items()}
                    else:
                        meta, body = json.loads(b, parse_float=Decimal)
                        if meta["sourceid"] != spec["database_id"] or not isinstance(body,list):
                            raise ValueError("Unexpected database response")
                        vals = {r["date"].replace("M", "-").replace("Q", "-Q"): r["value"] for r in body
                                if r["indicator"]["id"] == spec["series_id"] and r["country"]["id"] in ("VN", "VNM")}
                except (ValueError, KeyError, TypeError, ArithmeticError):
                    vals = {}  # An archived error response cannot contribute revision evidence.
                payloads[digest] = vals
            for p, val in payloads[digest].items():
                history[spec["code"]][p][datetime.fromisoformat(stamp)].add(val)
    counts = {}
    for code, keys in history.items():
        revised = withdrawn = conflicts = compared = 0
        for snapshots in keys.values():
            conflicts += any(len(v) > 1 for v in snapshots.values())
            if len(snapshots) < 2:
                continue
            compared += 1
            valid = [next(iter(v)) for _, v in sorted(snapshots.items()) if len(v) == 1]
            revised += len({v for v in valid if v is not None}) > 1
            withdrawn += any(v is not None and w is None for v, w in zip(valid, valid[1:]))
        counts[code] = (revised if compared else "", conflicts, withdrawn if compared else "")
    return counts


def research_inputs(data, coverage):
    sizes = defaultdict(dict)
    ids = {(r["dataset_id"],r["field"],r["dimension"],r["methodology"]): r["code"] for r in coverage.values()}
    conflicts = defaultdict(int)
    for path in (data / "raw/sbv_exports/research").glob("*/ledger.json"):
        state = load(path, {})
        objects = {r["sha256"]: r["bytes"] for r in state["receipts"]}
        for r in state["observations"]:
            code = ids.get((path.parent.name,r["field"],r["dimension"],r["methodology"]))
            if code:
                for e in r["evidence"]:
                    sizes[code][e["sha256"]] = objects[e["sha256"]]
        for r in state["review_queue"]:
            if r["reason"] == "CONFLICT":
                code = ids.get((path.parent.name,r["field"],r["dimension"],r["methodology"]))
                if code:
                    conflicts[code] += 1
    for r in load(data / "raw/sbv_pdf_research/observations.json", []):
        for sha in r["edition_hashes"]:
            f = data / "raw/sbv_pdf_research/objects" / (sha + ".pdf")
            if f.exists():
                sizes[r["code"]][sha] = f.stat().st_size
    return sizes, conflicts


def report(data, inventory):
    specs = indicator_catalog()
    api_state = load(data / "raw/macro/series_state.json", {})
    pdf_state = load(data / "raw/reports/series_state.json", {})
    fresh = {r["code"]: r for r in read_csv(data / "metadata/series_freshness.csv")}
    research = {r["code"]:r for r in read_csv(data / "metadata/sbv_research_coverage.csv")}
    collection_evidence = {r["dataset_id"]: r.get("collection_evidence", "")
                           for r in research.values()}
    registry = load(data / "metadata/source_review.json", {})
    purpose_columns = {
        "SBV Research Access": "small_scale_research",
        "SBV Historical Download": "historical_backfill",
        "SBV Scheduled Download": "periodic_automated_download",
        "SBV Local Storage": "local_storage",
        "SBV Azure Storage": "azure_storage",
        "SBV Research Display": "research_platform_display",
        "SBV Commercial Reuse": "commercial_reuse",
    }
    sbv_sizes, sbv_conflicts = research_inputs(data, research)
    changes = api_changes(data, specs)
    observations = defaultdict(list)
    for f in ("macro_observations.csv", "report_extracted_facts.csv"):
        for r in read_csv(data / "processed" / f):
            observations[r["code"]].append(r)
    sizes = {p.name.split(".")[0]: p.stat().st_size for archive in ("macro","reports")
             for p in (data / "raw" / archive / "objects").glob("*") if p.is_file()}
    result = []
    for inv in inventory:
        code = inv["Indicator Code"]
        obs = observations[code]
        p = sorted({r["period"] for r in obs})
        study = research.get(code, {})
        f = fresh.get(code, {})
        state = api_state.get(code, pdf_state.get(code, {}))
        extent = state.get("history_extent", {})
        complete = extent.get("status") == "COMPLETE" and bool(obs)
        frequency = inv["Current Frequency"]
        source_first, source_last = extent.get("first_period", ""), extent.get("last_period", "")
        first = p[0] if p else study.get("first_period","")
        last = p[-1] if p else study.get("latest_period","")
        count = len(p) if p else int(study.get("observation_count",0))
        legacy = not (obs or study) and bool(inv["Baseline rows"])
        if legacy:
            first, last, count = inv["Baseline first"], inv["Baseline latest"], inv["Baseline rows"]
        expected, pct, missing = "", "", ""
        if complete and frequency in ("A","M","Q") and source_first and source_last:
            axis = periods(source_first,source_last,frequency)
            if not set(p) <= set(axis):
                raise ValueError(f"{code}: collected period outside verified source bounds")
            expected = len(axis)
            missing = " ".join(sorted(set(axis)-set(p)))
            pct = round(100*len(p)/expected, 2)
        elif study and study["missing_periods"] != "null":
            missing = " ".join(json.loads(study["missing_periods"]))
        unique = {sha for r in obs for sha in (r.get("raw_sha256") or r.get("sha256","")).split()}
        storage = sum(sizes[k] for k in unique) if unique and unique <= sizes.keys() else ""
        rev, conflicts, withdrawn = changes.get(code, ("", "", ""))
        method = obs[0]["extraction_method"] if obs else ""
        if study:
            objects = sbv_sizes.get(code,{})
            storage = sum(objects.values()) if objects else ""
            if objects and study["format"] == "Official JSON export":
                conflicts = sbv_conflicts[code]
        if study or not obs:
            role = "BLOCKED_SOURCE" if study or code.startswith("target_") or not inv["Baseline rows"] else "HISTORICAL_REFERENCE"
        elif f.get("dataset") == "supporting":
            role = "HISTORICAL_REFERENCE"
        elif code.startswith("nso_yb_"):
            role = "FALLBACK_SOURCE"
        else:
            role = "PRIMARY_SOURCE"
        spec = specs.get(code, {})
        dataset = study.get("dataset_id") or spec.get("database_id") or (
            "EXR" if method == "api_cross_rate" else inv["Report Series"] if obs else "")
        if code.startswith("target_") and inv["Source"] == "SBV":
            dataset = inv["Source URL"].rsplit("/", 1)[-1]
        access = {}
        if study or (code.startswith("target_") and inv["Source"] == "SBV"):
            channel = "sbv_periodic_pdf" if dataset in ("22", "23") else "sbv_public_export"
            access = registry[channel]["dataset_reviews"][dataset]
        collected_at = (f.get("last_successful_fetch") or study.get("last_successful_fetch")
                        or max((r.get("retrieved_at","") for r in obs), default=""))
        result.append({
            "Indicator Code":code,"Indicator Name":inv["Indicator Name"],"Priority":inv["Priority"],
            "Source":inv["Source"],"Source URL":inv["Source URL"],"Dataset ID":dataset,
            "Collection Method":inv["Collection Method"],"Native Observation Frequency":frequency,
            "Target Frequency":inv["Target Frequency"],"Publication Frequency":inv["Publication Frequency"] or "Unverified",
            "Collection Frequency":inv["Collection Frequency"],"Actual Update Frequency":inv["Actual Update Frequency"],
            "Reporting Lag":inv["Reporting Lag"],"Source Earliest Available Period":source_first,
            "Source Latest Available Period":source_last,"Collected Earliest Period":first,"Collected Latest Period":last,
            "Expected Observations":expected,"Actual Observations":count,"Missing Periods":missing,
            "Historical Coverage (%)":pct,"Number of Revisions":rev,"Number of Conflicts":conflicts,
            "Withdrawn Keys":withdrawn,"Rights Status":inv["Rights Status"],"Production Eligibility":inv["Production Eligible"],
            "Sustainability Status":inv["Sustainability Status"],"Last Successful Fetch":collected_at,
            "Last New Observation":f.get("last_new_observation",""),"Automatic Update Status":
                "ARCHIVED" if study.get("dataset_id") == "22" or inv["Actual Update Frequency"].startswith("Collection retired")
                else f.get("last_poll_result") or ("RESEARCH_ONLY" if study else "DISABLED"),
            "Storage Size (unique source bytes)":storage,
            "Layer":f.get("dataset") or ("local_research" if study else "legacy/backlog"),
            "Role":"HISTORICAL_REFERENCE" if study.get("dataset_id")=="22" else role,
            "Full Historical Backfill": ("VERIFIED" if complete else "ARCHIVED" if dataset == "22"
                                       else "SOURCE_EXTENT_UNVERIFIED" if access else "UNVERIFIED"),
            "Local Collection Evidence":collection_evidence.get(str(dataset), "") if access else "",
            "Coverage Basis":("Published native period axis" if expected else "Observed research periods; full publication axis unverified" if study else
                              "Fixing calendar unverified" if frequency=="D" else "Source extent or calendar unverified"),
            "Latest Publication Timestamp":f.get("latest_publication_date","") or study.get("published_at",""),
            "Collection Timestamp":max((r.get("retrieved_at","") for r in obs),default="") or study.get("last_successful_fetch",""),
            "Latest Reference Period":last,
            "Latest Effective Date":last if frequency == "event" else "",
            "Blocker":inv["Blocker"],
            "SBV Rights Checked On": access.get("checked_on", ""),
            "SBV Portal Metadata Updated": access.get("portal_metadata_updated", ""),
            **{column: access["purposes"][purpose]["status"] if access else ""
               for column, purpose in purpose_columns.items()},
        })
    return result


def publish(data, inventory):
    rows = report(data, inventory)
    save_csv(data / "metadata/historical_coverage.csv", rows[0].keys(), rows)
    return rows

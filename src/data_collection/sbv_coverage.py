"""Export research coverage for the inventory without mixing SBV facts into production."""
import argparse
import csv
import json
import os
import re
import tempfile
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .macro_collector import DATA, save_csv
from .macro_http import writer_lock
from .sbv_ledger import CODES, VERSION as LEDGER_VERSION, _missing, build, merged_windows
from .sustainability import period_end


CSV_FIELDS = ("code","dataset_id","category","frequency","period","value","unit","dimension","methodology",
              "currency","bound","field","source_url","effective_date","published_at","retrieved_at",
              "validation_status","rights_status","parser_version","provenance","inputs","review_reasons")


def series_code(ds, obs):
    suffix = obs["dimension"]
    if ds in (353,354):
        suffix += obs["methodology"].removeprefix("sbv_monthly_")
    if not suffix:
        return obs["code"]
    ascii_name = unicodedata.normalize("NFKD", suffix.lower().replace("đ","d")).encode("ascii","ignore").decode()
    return obs["code"] + "_" + re.sub("[^a-z0-9]+","_",ascii_name).strip("_")


def _windows(records):
    spans = [(date.fromisoformat(r["start"]), date.fromisoformat(r["end"])) for r in records]
    return [[lo.isoformat(),hi.isoformat()] for lo,hi in merged_windows(spans)]


def _uncovered(spans, replacements):
    """Subtract completed exports and explicit empty responses from previously clipped windows."""
    one_day = timedelta(days=1)
    gaps = []
    replacements = [(date.fromisoformat(lo), date.fromisoformat(hi)) for lo, hi in replacements]
    for lo, hi in spans:
        cursor, end = date.fromisoformat(lo), date.fromisoformat(hi)
        for start, stop in replacements:
            if stop < cursor:
                continue
            if start > end:
                break
            if start > cursor:
                gaps.append([cursor.isoformat(), (start-one_day).isoformat()])
            cursor = max(cursor, stop+one_day)
            if cursor > end:
                break
        if cursor <= end:
            gaps.append([cursor.isoformat(), end.isoformat()])
    return gaps


def _write_observation(writer, *, evidence, review_reasons=(), **fields):
    writer.writerow(dict(category="exchange_rate" if fields["dataset_id"]==1 else "banking_system",
                         validation_status="REVIEW_REQUIRED" if review_reasons else "REPLAY_VERIFIED",
                         review_reasons=json.dumps(review_reasons,ensure_ascii=False,separators=(",",":")),
                         rights_status="LOCAL_RESEARCH_ONLY", provenance=json.dumps(
                             evidence,ensure_ascii=False,separators=(",",":")), **fields))


def research_coverage(data, writer=None):
    output = []
    for ds in sorted(CODES):
        folder = data / "raw/sbv_exports/research" / str(ds)
        state = build(folder)
        if not state["receipts"]:
            raise ValueError(f"Missing original export receipts for dataset {ds}")
        receipts = state["receipts"]
        notices_path = folder/"public_no_data.json"
        notices = [r for r in json.loads(notices_path.read_bytes()) if r["status"]=="PORTAL_NO_DATA"] if notices_path.exists() else []
        attempted = _windows([*receipts,*notices])
        empty = _windows(notices)
        clipped = _windows(r for r in receipts if r["status"]=="POSSIBLE_EXPORT_LIMIT")
        completed = _windows([*(r for r in receipts if r["status"] in ("CAPTURED","EMPTY_EXPORT")), *notices])
        residual = _uncovered(clipped, completed)
        unresolved = _windows(r for r in receipts if r["status"]=="FILTER_DAY_UNVERIFIED")
        status_path = folder/"backfill_status.json"
        checkpoint = json.loads(status_path.read_bytes()) if status_path.exists() else {}
        summary = f"{len(receipts)} export receipts, {len(notices)} explicit no-data notices"
        summary += "; answered " + ", ".join(f"{lo}/{hi}" for lo,hi in attempted)
        if checkpoint.get("scope"):
            summary += f"; {checkpoint['state']} for {' to '.join(checkpoint['scope'])}"
        if checkpoint.get("unresolved_capped_dates"):
            summary += f"; {len(checkpoint['unresolved_capped_dates'])} days still at the file limit"
        if clipped:
            summary += ("; unresolved clipped spans: " + ", ".join(f"{lo}/{hi}" for lo,hi in residual)
                        if residual else "; every clipped span is covered by replacement responses")
        if writer:
            by_path = {f"{r['start']}_{r['end']}_{r['sha256']}.json":r for r in receipts}
            dataset_reasons = [r["reason"] for r in state["review_queue"] if r.get("level")=="dataset"]
            field_reasons = defaultdict(list)
            for issue in state["review_queue"]:
                if issue.get("level") == "field":
                    field_reasons[issue["code"]].append(issue["reason"])
            for o in state["observations"]:
                reasons = dataset_reasons + field_reasons[o["code"]]
                if o.get("scope_note"):
                    reasons.append("Source credit record carries a scope note")
                evidence = [{k:ref[k] for k in ("sha256","row","receipt")} for ref in o["evidence"]]
                stamp = max(by_path[ref["receipt"]]["downloaded_at"] for ref in evidence)
                _write_observation(writer,code=series_code(ds,o), dataset_id=ds,
                    frequency=state["coverage"][0]["frequency"],period=o["period"],value=o["value"],
                    unit=o["unit"],dimension=o["dimension"],methodology=o["methodology"],field=o["field"],
                    source_url=receipts[0]["source_url"], retrieved_at=stamp, parser_version=LEDGER_VERSION,
                    currency="VND" if o["unit"]=="billion VND" else "",
                    effective_date=o["period"] if ds==403 else "",
                    inputs=json.dumps(o["inputs"],ensure_ascii=False,separators=(",",":")) if o.get("inputs") else "",
                    review_reasons=reasons, evidence=evidence)
        for item in state["coverage"]:
            row = {**item, "dataset_id":ds, "format":"Official JSON export",
                   "windows":state["windows"], "query_gaps":state["window_gaps"]}
            row["code"] = series_code(ds,item)
            row.update(attempted_windows=attempted, no_data_windows=empty, unresolved_filter_windows=unresolved,
                       clipped_windows=clipped, unresolved_clipped_windows=residual, collection_evidence=summary)
            row["query_issues"] = ", ".join(sorted({r["status"] for r in state["receipts"]
                                                      if r["status"] not in ("CAPTURED","EMPTY_EXPORT")}))
            output.append(row)
    pdf = data / "raw/sbv_pdf_research/observations.json"
    download_path = pdf.parent / "public_downloads.json"
    transfers = defaultdict(list)
    for r in json.loads(download_path.read_bytes()).values() if download_path.is_file() else ():
        if r.get("downloaded_at"):
            transfers[r["sha256"]].append(r["downloaded_at"])
    groups = defaultdict(list)
    for r in json.loads(pdf.read_bytes()):
        if not r.get("downloaded_at"):
            r["downloaded_at"] = max((stamp for sha in r["edition_hashes"] for stamp in transfers[sha]), default="")
        groups[r["code"]].append(r)
        if writer and r["dataset_id"]==23:
            _write_observation(writer,code=r["code"],dataset_id=23,frequency=r["frequency"],period=r["period"],
                value=r["value"],unit=r["unit"],dimension=r["tenor"],methodology=r["scope"],bound=r["bound"],
                currency=r["currency"],field=r["locator"],source_url=r["source_url"],parser_version=r["parser_version"],
                retrieved_at=r.get("downloaded_at",""),
                evidence=[{"sha256":sha,"page":r["page"],"parser":r["parser_version"]} for sha in r["edition_hashes"]])
    listing_path = pdf.parent/"listing_23.json"
    listing = json.loads(listing_path.read_bytes()) if listing_path.is_file() else {}
    for code, observations in sorted(groups.items()):
        r = observations[0]
        periods = {o["period"] for o in observations}
        output.append(dict(code=code, dimension=r["tenor"], methodology=r["scope"], field=code,
            unit=r["unit"], frequency=r["frequency"], first_period=min(periods), latest_period=max(periods),
            observation_count=len(periods), missing_periods=_missing(periods,r["frequency"]),
            calendar="published editions with local originals", last_successful_fetch=max((o.get("downloaded_at","") for o in observations),default=""),
            published_at=None, dataset_id=r["dataset_id"], format="Official periodic PDF",
            windows=[],query_gaps=[],query_issues="Publication of every calendar month unverified",
            attempted_windows=[], no_data_windows=[], unresolved_filter_windows=[], clipped_windows=[], unresolved_clipped_windows=[],
            collection_evidence=(f"Public PDF index: {listing['matching_cards']} matching cards; "
                                 f"{len(listing['matching_months'])} distinct months for "
                                 f"{listing['requested_start']}/{listing['requested_end']}, checked {listing['checked_at']}")
                                if r["dataset_id"]==23 and listing else "Archived local editions"))
    if len(output) != len({r["code"] for r in output}):
        raise ValueError("Duplicate research series identity")
    for r in output:
        for key in ("windows","query_gaps","missing_periods","attempted_windows","no_data_windows",
                    "unresolved_filter_windows","clipped_windows","unresolved_clipped_windows"):
            r[key] = json.dumps(r[key],separators=(",",":"))
        today = datetime.now(timezone(timedelta(hours=7))).date()
        last = period_end(r["latest_period"], "D" if r["frequency"] == "W" else r["frequency"])
        r.update(as_of=today.isoformat(), age_of_sample_days=(today-last).days,
                 source_status="LIVE_POC_VERIFIED",freshness_status="UNVERIFIED",
                 sustainability_status="UNVERIFIED",production_eligible="No")
    return output


def publish(data):
    """Verify original JSON/PDFs and rebuild the queryable private dataset before its coverage metadata."""
    from .sbv_pdf import replay
    folder = data/"raw/sbv_exports/research"
    with writer_lock(folder/"writer.lock"), writer_lock(data/"raw/sbv_pdf_research/writer.lock"):
        replay(data)
        path = folder/"observations.csv"
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=folder,delete=False,mode="w",encoding="utf-8",newline="") as f:
                temp = Path(f.name)
                writer = csv.DictWriter(f,CSV_FIELDS,lineterminator="\n")
                writer.writeheader()
                rows = research_coverage(data,writer)
            if not rows:
                raise ValueError("No research coverage")
            os.replace(temp,path)
            save_csv(data/"metadata/sbv_research_coverage.csv",rows[0].keys(),rows)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir",type=Path,default=DATA)
    publish(parser.parse_args().data_dir)

"""Temporal replay of frozen API collectors on disjoint reference years (current vintage)."""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

from .macro_collector import DATA, normalize, observation_change, read_observations, save_csv, sources, validate_value
from .macro_http import Archive, writer_lock
from . import norges_fx, wdi


def vintage_query(versions):
    if len(set(versions)) != len(versions) or any(not re.fullmatch(r"20\d{2}(0[1-9]|1[012])", v) for v in versions):
        raise ValueError("Expected distinct WDI versions in YYYYMM format")
    ids = sorted(s["series_id"] for s in wdi.SERIES if s["source"] == "WDI")
    years = range(int(min(versions)[:4]) - 5, int(max(versions)[:4]) + 1)
    periods = {f"YR{year}" for year in years}
    url = ("https://api.worldbank.org/v2/sources/57/country/VNM/series/" + ";".join(ids)
           + "/time/" + ";".join(sorted(periods)) + "/version/" + ";".join(versions)
           + "?format=json&per_page=1000")
    return ids, periods, url


def vintage_grid(payload, ids, versions, periods):
    """Validate the entire requested country/series/edition/year grid, including explicit nulls."""
    response = json.loads(payload, parse_float=Decimal)
    if response["source"]["id"] != "57" or int(response["pages"]) != 1:
        raise ValueError("Incomplete WDI vintage query")
    observations = {}
    for row in response["source"]["data"]:
        dims = {d["concept"]: d["id"] for d in row["variable"]}
        s, v, p = dims["Series"], dims["Version"], dims["Time"]
        key = s, v, p[2:]
        if (set(dims) != {"Country", "Version", "Series", "Time"} or len(row["variable"]) != 4
                or dims["Country"] != "VNM" or s not in ids or v not in versions or p not in periods
                or key in observations):
            raise ValueError("Unexpected WDI archive key")
        observations[key] = row["value"]
    if len(observations) != len(ids) * len(versions) * len(periods):
        raise ValueError("Missing WDI archive dimensions")
    return observations


def vintage_periods(archive, versions):
    """Inspect reference-period availability in immutable WDI edition identifiers."""
    if not versions:
        return {}, "", ""
    ids, periods, url = vintage_query(versions)
    latest = {s: dict.fromkeys(versions, "") for s in ids}
    for (series, edition, period), value in vintage_grid(archive.get(url), ids, versions, periods).items():
        if value is not None:
            latest[series][edition] = max(latest[series][edition], period)
    return latest, url, archive.index[url]["sha256"]


def edition_snapshots(data):
    """Normalize real WDI archive editions with the production normalizer; no transport or writes."""
    with (data / "metadata/wdi_vintages.csv").open(encoding="utf8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    versions = sorted({r["edition"] for r in rows})
    ids, periods, url = vintage_query(versions)
    evidence = {(r["raw_sha256"], r["source_url"], r["as_of"]) for r in rows}
    if len(evidence) != 1:
        raise ValueError("Expected a single WDI archive receipt")
    digest, cited_url, as_of = evidence.pop()
    if cited_url != url or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid WDI archive reference")
    raw = data / "raw/wdi-vintages"
    entry = json.loads((raw / "requests.json").read_bytes())[url]
    receipts = [r for r in [entry, *entry.get("history", [])] if r["sha256"] == digest]
    payload = (raw / "objects" / digest).read_bytes()
    if not receipts or hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("WDI vintage payload differs from archived receipt")
    grid = vintage_grid(payload, ids, versions, periods)
    specs = {s["series_id"]: s for s in wdi.SERIES if s["source"] == "WDI"}
    reference = {(r["code"], r["edition"]): r["latest_reference_period"] for r in rows}
    if len(reference) != len(rows) or len(rows) != len(specs) * len(versions):
        raise ValueError("Incomplete WDI edition audit")
    snapshots = {}
    stamp = receipts[0]["retrieved_at"]
    for edition in versions:
        snapshot = {}
        for series, spec in specs.items():
            values = [(p[2:], grid[series, edition, p[2:]]) for p in sorted(periods)]
            current = normalize(spec, values, {url: digest}, int(values[0][0]), date.fromisoformat(as_of),
                                stamp, {url: stamp})
            if max((p for p, r in current.items() if r is not None), default="") != reference[spec["code"], edition]:
                raise ValueError("Normalized WDI edition differs from published coverage")
            snapshot.update({(spec["code"], period): row for period, row in current.items()})
        snapshots[edition] = snapshot
    return digest, snapshots


def replay_editions(data):
    """Compare successive frozen publisher editions and repeat the latest one as a no-change control."""
    digest, snapshots = edition_snapshots(data)
    editions = list(snapshots)
    transitions = []
    for earlier, later in zip(editions, editions[1:] + editions[-1:]):
        before, after = snapshots[earlier], snapshots[later]
        changed = {}
        for code, period in sorted(before):
            action = observation_change(before[code, period], after[code, period])
            if action:
                changed.setdefault(code, {}).setdefault(action, []).append(period)
        counts = Counter()
        for reasons in changed.values():
            counts.update({key: len(periods) for key, periods in reasons.items()})
        transitions.append({"earlier": earlier, "later": later, "counts": dict(counts), "changes": changed})
    return {"source_id": "57", "raw_sha256": digest, "editions": editions, "requests": 0,
            "scope": "offline publisher editions; production normalization and key-level change detection",
            "transitions": transitions}


def refresh_vintages(data, today):
    """Monthly audit of country-specific releases. Keep prior evidence if a request fails."""
    target = data / "metadata/wdi_vintages.csv"
    raw = data / "raw/wdi-vintages"
    with writer_lock(raw / "writer.lock"):
        if target.exists():
            with target.open(encoding="utf8", newline="") as stream:
                snapshots = {row["as_of"] for row in csv.DictReader(stream)}
            if len(snapshots) == 1 and 0 <= (today - date.fromisoformat(snapshots.pop())).days < 30:
                return
        archive = Archive(raw)
        editions = "https://api.worldbank.org/v2/sources/57/version?format=json&per_page=400"
        index = json.loads(archive.get(editions))
        if int(index["pages"]) != 1 or index["source"][0]["id"] != "57":
            raise ValueError("Incomplete WDI edition listing")
        dates = sorted({r["id"] for r in index["source"][0]["concept"][0]["variable"]
                        if re.fullmatch(r"20\d{2}(0[1-9]|1[012])", r["id"]) and r["id"] <= today.strftime("%Y%m")})
        # Keep recent quarters across the year boundary, plus two prior year-end snapshots.
        selected = {}
        for v in dates:
            year = int(v[:4])
            if year >= today.year - 2:
                month = int(v[4:])
                recent = (today - date(year, month, 1)).days <= 400
                selected[year, (month - 1) // 3 if recent else 3] = v
        versions = sorted(selected.values())
        if len(versions) < 3:
            raise ValueError("Insufficient WDI releases for country-level comparison")
        observed, url, digest = vintage_periods(archive, versions)
        rows = [{"code": s["code"], "edition": v, "latest_reference_period": observed[s["series_id"]][v],
                 "as_of": today.isoformat(), "source_url": url, "raw_sha256": digest}
                for s in wdi.SERIES if s["source"] == "WDI" for v in versions]
        save_csv(target, rows[0].keys(), rows)


def replay(data, holdout_year, end_year, *, archive=None, save=True, frozen_horizon=False):
    if not 2016 <= holdout_year <= end_year:
        raise ValueError("Select a held-out year after the earliest reference window")
    archive = Archive(data / "raw/update-replay") if archive is None else archive
    published = {(r["code"], r["period"]): r["value"] for r in read_observations(data)}
    results = []
    for spec, fetch in sources():
        code = spec["code"]
        row = {"code": code, "baseline_end_year": holdout_year - 1, "holdout_start_year": holdout_year,
               "holdout_end_year": end_year, "parser_version": "", "baseline_count": "", "baseline_latest": "",
               "holdout_count": "", "holdout_latest": "", "result": "", "raw_sha256": "", "error": ""}
        digests = set()

        def get(url):
            payload = archive.get(url)
            digests.add(archive.index[url]["sha256"])
            return payload

        try:
            for label, start, end in (("baseline", max(2015, holdout_year - 4), holdout_year - 1),
                                      ("holdout", holdout_year, end_year)):
                observed = {}
                for period, value, *_ in fetch(spec, start, end, get):
                    if value is None:
                        continue
                    if not start <= int(period[:4]) <= end or period in observed:
                        raise ValueError("Duplicate key or period outside replay window")
                    observed[period] = validate_value(spec, value)
                expected = {p: v for (c, p), v in published.items() if c == code and start <= int(p[:4]) <= end}
                if frozen_horizon:
                    # Preserve the audited vintage when newer periods have since been appended.
                    horizon = max(observed, default="")
                    expected = {period: value for period, value in expected.items() if period <= horizon}
                if observed != expected:
                    raise ValueError(f"{label}: live window differs from validated dataset; check revisions")
                row[label + "_count"] = len(observed)
                row[label + "_latest"] = max(observed, default="")
            row["parser_version"] = (norges_fx.PARSER_VERSION if spec.get("extraction_method") == "api_cross_rate"
                                     else wdi.PARSER_VERSION)
            row["result"] = "NEW_PERIODS_VERIFIED" if row["holdout_count"] else "NO_NEW_DATA"
        except Exception as exc:
            row.update(result="FAILED", error=str(exc))
        row["raw_sha256"] = " ".join(sorted(digests))
        results.append(row)
    if save:
        save_csv(data / "metadata/update_replay.csv", results[0].keys(), results)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--holdout-year", type=int)
    mode.add_argument("--vintage-replay", action="store_true", help="Replay local WDI editions without network access")
    parser.add_argument("--end-year", type=int, default=date.today().year)
    args = parser.parse_args()
    if args.vintage_replay:
        print(json.dumps(replay_editions(args.data_dir), indent=2))
        raise SystemExit(0)
    results = replay(args.data_dir, args.holdout_year, args.end_year)
    print(dict(Counter(r["result"] for r in results)))
    raise SystemExit(int(any(r["result"] == "FAILED" for r in results)))

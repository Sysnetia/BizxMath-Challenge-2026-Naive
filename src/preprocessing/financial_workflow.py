"""Incremental offline integration of the bank team's handoffs. Outputs stay in local research."""
import csv
import hashlib
import io
import json
import os
from collections import Counter
from pathlib import Path
from types import ModuleType

from src.data_collection.macro_http import atomic_write, write_json, writer_lock
from src.ingestion.storage import compute_sha256_file
from . import bank_benchmarks, statement_audit

VERSION = 3
# Only run this reviewed calculator; data directories can also contain untrusted Python files.
ENGINE = "7a3de3382f3d705c8da2ad23e9b9a7efb99e6baf08d8990f4e07f78f666ee253"
FILES = {
    "engine": "banking_valuation/bank_valuation.py",
    "workbook": "banking_financials/BCTC_27_ngan_hang_da_hieu_chinh.xlsx",
    "corrections": "banking_financials/inputs/corrections.csv",
    "opening": "banking_financials/inputs/opening_overrides.csv",
    "nim": "banking_financials/inputs/reported_nim.csv",
    "prices": "market-data/27_banks_daily_market_cap.csv",
    "trades": "banking_valuation/inputs/raw_trade_prices.csv",
    "disclosures": "banking_valuation/inputs/annual_valuation.csv",
    "shares": "banking_valuation/inputs/share_basis.csv",
    "splits": "banking_valuation/inputs/split_events.csv",
}


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _retired_origin(workbook):
    """Inspect the issuer locator cells rather than guessing provenance from .md filenames."""
    from openpyxl import load_workbook

    source = load_workbook(workbook, read_only=True, data_only=True)
    try:
        for row in source["Tra cứu"].values:
            if any(word in str(row[5]).casefold() for word in ("tinixai", "ocr_annual_financials")):
                return True
        return False
    finally:
        source.close()


def _owners(path):
    source = path.read_bytes().replace(b"\r\n", b"\n")
    if _digest(source) != ENGINE:
        raise ValueError("Owner calculator changed: review the new version before execution")
    engine = ModuleType("bizmath_reviewed_bank_calculator")
    exec(compile(source, str(path), "exec"), engine.__dict__)
    return engine


def _put(directory, payload):
    digest = _digest(payload)
    path = directory / "objects" / digest
    if not path.is_file() or compute_sha256_file(path) != digest:
        atomic_write(path, payload)
    return digest


def _csv(frame):
    return frame.to_csv(index=False, date_format="%Y-%m-%d", float_format="%.12g", lineterminator="\n").encode()


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _read_frame(directory, digest):
    import pandas as pd
    return pd.read_csv(directory / "objects" / digest)


def _read_json(directory, digest):
    return json.loads((directory / "objects" / digest).read_bytes())


def _available(directory, outputs):
    return all((directory / "objects" / v).is_file() and
               compute_sha256_file(directory / "objects" / v) == v for v in set(outputs.values()))


def _ratios(directory, inputs, engine, previous, signatures, out, issues):
    import pandas as pd
    keys = ["symbol", "fiscal_year"]
    corrections = pd.read_csv(inputs["corrections"])
    facts, warnings, revisions, lineage = statement_audit.audit_workbook(inputs["workbook"], engine, corrections)
    out["statement_lineage"] = _put(directory, _json(lineage))
    out["clean_statements"] = _put(directory, _csv(facts.sort_values(keys)))
    issues.extend(warnings)
    opening = pd.read_csv(inputs["opening"])
    reported = pd.read_csv(inputs["nim"])
    engine.require_unique(opening, keys + ["field"], "opening balances")
    engine.require_unique(reported, keys, "reported NIM")
    if (not opening.empty and (opening.source.isna().any() or not opening.field.isin(facts.columns).all())
            or not reported.empty and reported.nim_reported_source.isna().any()):
        raise ValueError("Missing opening balance provenance")
    changed = []
    active = set()
    for bank, rows in facts.groupby("symbol", sort=True):
        for y in sorted(rows.fiscal_year):
            y = int(y)
            key = f"ratios/{bank}/{y}"
            active.add(key)
            subset = rows.loc[rows.fiscal_year.isin([y-1, y])]
            override = opening.loc[(opening.symbol == bank) & (opening.fiscal_year == y)]
            nim = reported.loc[(reported.symbol == bank) & (reported.fiscal_year == y)]
            token = _digest(_csv(subset) + _csv(override) + _csv(nim))
            if previous.get(key) != token or key not in out:
                values = engine.annual_ratios(subset, override)
                values = values.loc[values.fiscal_year == y].merge(nim, on=keys, how="left", validate="1:1")
                values = values.merge(subset[keys+["assets"]], on=keys, validate="1:1")
                out[key] = _put(directory, _csv(values))
                changed.append(key)
            signatures[key] = token
    for key in list(out):
        if key.startswith("ratios/") and key not in active:
            del out[key]
            changed.append(key)
    if not active:
        raise ValueError("Empty annual statement workbook")
    return changed, {"bank_years":len(active), "banks":int(facts.symbol.nunique()), "corrections":revisions,
                     "reconciled_derivations": sum(r["method"] == "reconciled_components" for r in lineage),
                     "abb_reconciled_derivations": sum(r["symbol"] == "ABB" and r["method"] == "reconciled_components" for r in lineage),
                     "abb_years":int((facts.symbol == "ABB").sum())}


def _session_signatures(frame, day):
    # Stable SHA per row so a revision can be located by its economic key.
    cols = frame.columns.to_list()
    j = cols.index(day)
    return {str(row[j])[:10]: _digest(_json([str(x) for x in row]))
            for row in frame.itertuples(index=False, name=None)}


def valid_sessions(prices):
    """Check source quality flags and reconcile the actual OHLC values before valuation."""
    cols = ["open", "high", "low", "close", "volume"]
    finite = prices[cols].notna().all(axis=1) & prices[cols].abs().lt(float("inf")).all(axis=1)
    return (finite & prices.ohlc_valid.eq(True) & prices.low.gt(0) & prices.volume.ge(0)
            & prices.high.ge(prices[["open", "close", "low"]].max(axis=1))
            & prices.low.le(prices[["open", "close"]].min(axis=1)))


def _valuation(directory, inputs, engine, last_year, prev_year, out):
    import pandas as pd
    frames = {name:pd.read_csv(inputs[name]) for name in ("prices", "trades", "disclosures", "shares", "splits")}
    key_cols = {"prices":"date","trades":"price_date","disclosures":"fiscal_year","shares":"start_date","splits":"ex_date"}
    for name, frame in frames.items():
        engine.require_unique(frame, ["symbol",key_cols[name]], name)
        if set(frame.symbol) - set(engine.BANKS):
            raise ValueError(f"{name} includes an unexpected symbol")
    prices = frames["prices"]
    if prices.empty or prices.close.dropna().empty:
        raise ValueError("No market sessions")
    cutoff = str(prices.loc[prices.close.notna(), "date"].max())[:10]
    prior = _read_json(directory, out["market_index"]) if "market_index" in out else {}
    new_index = {}
    recomputed = {}
    for bank in engine.BANKS:
        subsets = {k:v.loc[v.symbol==bank] for k,v in frames.items()}
        sessions = subsets["prices"]
        old = prior.get(bank,{})
        index = {k:_session_signatures(v,key_cols[k]) for k,v in subsets.items()}
        new_index[bank] = index
        key = "valuation/" + bank
        if sessions.empty or sessions.close.dropna().empty:
            if key in out:
                del out[key]
                recomputed[bank]=0
            continue
        # Revisions to disclosure/ownership intervals may affect every subsequent session
        # and availability boundaries. Recompute only that issuer's history.
        full = (key not in out or last_year != prev_year or any(index[k] != old.get(k)
                for k in ("disclosures","shares","splits")))
        days = set(sessions.date)
        changed = set()
        for k in ("prices","trades"):
            prev = old.get(k,{})
            changed.update(day for day in set(index[k]) | set(prev) if index[k].get(day)!=prev.get(day))
        if not full and not changed:
            continue
        # Adding/removing the first eligible session after an announcement can change the
        # derived start date on older stored rows. Recheck that bank on historical edits.
        prior_dates = set(_read_frame(directory, out[key]).price_date) if key in out else set()
        priced_days = set(sessions.loc[sessions.close.notna(), "date"])
        if prior_dates - priced_days or any(day <= max(prior_dates) for day in priced_days-prior_dates if prior_dates):
            full = True
        if full:
            selected = days
        else:
            # Include the original boundary plus one first session after each documented
            # publication so the point-in-time join matches an independent full replay.
            priced = sorted(sessions.loc[sessions.close.notna(),"date"].astype(str))
            from bisect import bisect_right
            anchors = {priced[0]}
            for stamp in subsets["disclosures"].publication_date.dropna():
                i = bisect_right(priced,str(stamp)[:10])
                if i < len(priced):
                    anchors.add(priced[i])
            selected = (days & changed) | anchors
        selection = sessions.loc[sessions.date.isin(selected)].copy()
        selection["ohlc_valid"] = valid_sessions(selection)
        hist, _, _ = engine.make_history(io.StringIO(selection.to_csv(index=False)),
                                         inputs["disclosures"].parent, None, last_year)
        hist = hist.drop(columns=["cutoff_date","start_date","end_date"])
        bad = ~hist.ohlc_valid.eq(True) | hist.close_vnd.le(0)
        if bad.any():
            hist.loc[bad, ["close_vnd","pe","pb","market_cap_vnd","market_cap_registered_proxy_vnd"]] = float("nan")
            hist.loc[bad, ["pe_missing_reason","pb_missing_reason"]] = "invalid_session"
            hist.loc[bad, "market_cap_method"] = "unverified"
        if not full:
            hist = hist.loc[hist.price_date.dt.strftime("%Y-%m-%d").isin(changed)]
            existing = _read_frame(directory,out[key])
            existing = existing.loc[~existing.price_date.isin(changed)]
            # Serialize new rows exactly as when processing a complete bank.
            fresh = pd.read_csv(io.BytesIO(_csv(hist))) if not hist.empty else existing.iloc[:0]
            hist = pd.concat([existing, fresh], ignore_index=True).sort_values("price_date")
        recomputed[bank] = len(selection)
        out[key] = _put(directory, _csv(hist))
    out["market_index"] = _put(directory, _json(new_index))
    return cutoff, recomputed


def _screen(directory, engine, out, inputs, cutoff, financial_year):
    import pandas as pd
    frames = [_read_frame(directory,v).tail(1) for k,v in out.items() if k.startswith("valuation/")]
    if not frames:
        raise ValueError("No available market sessions for screening")
    history = pd.concat(frames,ignore_index=True)
    history["price_date"] = pd.to_datetime(history.price_date)
    ratios = pd.concat([_read_frame(directory,v) for k,v in out.items()
                        if k.startswith("ratios/") and k.endswith("/"+str(financial_year))],ignore_index=True)
    events = pd.read_csv(inputs["disclosures"])
    known = events.loc[events.fiscal_year.eq(financial_year) &
                       (pd.to_datetime(events.publication_date) < pd.Timestamp(cutoff)), "symbol"]
    ratios = ratios.loc[ratios.symbol.isin(known)]
    screen, groups, members = engine.screen(history, ratios, pd.Timestamp(cutoff), financial_year)
    out["screener"] = _put(directory, _csv(screen))
    out["valuation_group_medians"] = _put(directory, _csv(groups))
    out["valuation_group_members"] = _put(directory, _csv(members))

def run(data, *, state_dir, handoff_root=None):
    """Return research stage results; atomically keep a complete last-good manifest.

    The operator supplies a local checkout/export of the owners' handoff via
    BIZMATH_FINANCIAL_ROOT. Never execute an unreviewed calculator or publish its raw data.
    """
    data = Path(data)
    root = Path(handoff_root or os.environ.get("BIZMATH_FINANCIAL_ROOT", data.parent)).resolve()
    directory = Path(state_dir)
    with writer_lock(directory / ".lock"):
        snapshot = directory / "current.json"
        prev = json.loads(snapshot.read_bytes()) if snapshot.is_file() else {}
        if prev:
            record = {key: value for key, value in prev.items() if key != "manifest_sha256"}
            manifest_sha = _digest(_json(record))
            if (prev.get("manifest_sha256") != manifest_sha or
                    not _available(directory, {"manifest": manifest_sha})):
                return {"status": "REVIEW_REQUIRED", "reason": "Prior financial manifest checksum mismatch",
                        "requests": 0}
        inputs = {k:root / v for k,v in FILES.items()}
        missing = [FILES[k] for k,p in inputs.items() if not p.is_file()]
        if missing:
            return {"status":"BLOCKED","source":"bank_team","missing_inputs":missing,
                    "last_good":prev.get("manifest_sha256"),"requests":0}
        optional = data / "raw" / "financials" / "handoff" / "bank_indicators.csv"
        hashes = {k:compute_sha256_file(p) for k,p in inputs.items()}
        hashes["benchmark_contract"] = compute_sha256_file(optional) if optional.is_file() else None
        prior = prev.get("input_sha256",{})
        changed = {k for k,h in hashes.items() if prior.get(k)!=h}
        if prev.get("version") != VERSION or not _available(directory,prev.get("outputs",{})):
            prev = {}
            changed = set(hashes)
        if not changed and prev:
            return {"status":"NO_CHANGE","last_good":prev["manifest_sha256"],"requests":0,
                    "stages":prev["stages"],"recomputed_ratios":0,"recomputed_sessions":0,
                    "screen_rebuilt":False,"findings":prev["findings"],"facts":prev["facts"],
                    "review_queue":[prev["outputs"]["statement_findings"],prev["outputs"]["market_findings"]]}
        try:
            if ("workbook" in changed or not prev) and _retired_origin(inputs["workbook"]):
                return {"status": "REVIEW_REQUIRED", "reason": "RETIRED_SOURCE_QUARANTINE",
                        "requests": 0, "last_good": prev.get("manifest_sha256")}
            engine = _owners(inputs["engine"])
            out = dict(prev.get("outputs",{}))
            previous = prev.get("ratio_inputs",{})
            signatures = {}
            facts = prev.get("facts",{})
            if changed & {"workbook","opening","nim","corrections","engine"}:
                financial_issues = []
                ratio_keys, facts = _ratios(directory, inputs, engine, previous, signatures, out, financial_issues)
                out["statement_findings"] = _put(directory,_json(financial_issues))
            else:
                signatures = previous
                ratio_keys = []
                financial_issues = _read_json(directory, out["statement_findings"])
            years = {int(k.split("/")[-1]) for k in out if k.startswith("ratios/")}
            last_year = max(years)
            prev_year = prev.get("last_fiscal_year")
            if last_year != prev_year or changed & {"prices","trades","disclosures","shares","splits","engine"}:
                cutoff, sessions = _valuation(directory,inputs,engine,last_year,prev_year,out)
                # Coverage of all banks is retained even if this update touched just one.
                existing = _read_json(directory,out["market_findings"]) if "market_findings" in out else []
                keyed = {(r["symbol"],r["period"],r["rule"]):r for r in existing}
                for bank in sessions:
                    key = "valuation/" + bank
                    if key in out:
                        frame = _read_frame(directory,out[key])
                        keyed = {k:v for k,v in keyed.items() if k[0]!=bank}
                        for stamp in frame.loc[frame.pe_missing_reason.eq("invalid_session"),"price_date"]:
                            item = {"symbol":bank,"period":str(stamp)[:10],"field":"close","rule":"INVALID_SESSION"}
                            keyed[(bank,item["period"],item["rule"])]=item
                    else:
                        keyed = {k:v for k,v in keyed.items() if k[0]!=bank}
                out["market_findings"] = _put(directory,_json(list(keyed.values())))
            else:
                cutoff, sessions = prev["cutoff"], {}
            eligible = [year for year in years if year < int(cutoff[:4])]
            if not eligible:
                raise ValueError("No closed financial year before market cutoff")
            financial_year = max(eligible)
            refresh = bool(sessions or prev.get("screen_year") != financial_year or
                           changed & {"disclosures"} or any(k.endswith("/"+str(financial_year)) for k in ratio_keys))
            if refresh:
                _screen(directory,engine,out,inputs,cutoff,financial_year)
            benchmark = "BLOCKED"
            if optional.is_file():
                if "benchmark_contract" in changed or "bank_benchmarks" not in out:
                    # Use the existing vetted contract, including scope, formula and rights.
                    from tempfile import TemporaryDirectory
                    with TemporaryDirectory(dir=directory) as temp:
                        target = Path(temp) / "benchmarks.csv"
                        bank_benchmarks.write_benchmarks(optional,target)
                        with target.open(encoding="utf8",newline="") as stream:
                            if not any(csv.DictReader(stream)):
                                raise ValueError("Benchmark handoff contains no valid observations")
                        out["bank_benchmarks"] = _put(directory,target.read_bytes())
                benchmark = "VALIDATED_LOCAL"
            else:
                out.pop("bank_benchmarks",None)
            stages = {"financial_statements":"RESEARCH_ONLY","annual_ratios":"RESEARCH_ONLY",
                      "valuation":"RESEARCH_ONLY","screener":"RESEARCH_ONLY",
                      "valuation_group_medians":"RESEARCH_ONLY","bank_benchmarks":benchmark,
                      "official_statement_poll":"BLOCKED","financial_publication":"BLOCKED"}
            market_issues = _read_json(directory,out["market_findings"])
            findings = Counter(v["rule"] for v in financial_issues + market_issues)
            record = {"version":VERSION,"layer":"quarantined_team_handoff","rights":"PUBLICATION_UNVERIFIED",
                      "source_lineage":"Workbook OCR locators have no matching issuer-original digest receipts.",
                      "allowed_uses":["local_reconciliation"], "approved_for_platform":False,
                      "cutoff":cutoff,"last_fiscal_year":last_year,"screen_year":financial_year,
                      "input_sha256":hashes,"ratio_inputs":signatures,"outputs":out,"facts":facts,
                      "stages":stages,"findings":dict(findings)}
            # Confirm the exact inputs are still available before advancing the public pointer.
            if any(compute_sha256_file(p)!=hashes[k] for k,p in inputs.items()) or (
                    (compute_sha256_file(optional) if optional.is_file() else None) != hashes["benchmark_contract"]):
                raise ValueError("Handoff changed during the run; retry from last good snapshot")
            record["manifest_sha256"] = _put(directory,_json(record))
            write_json(snapshot,record)
            return {"status":"UPDATED","last_good":record["manifest_sha256"],"stages":stages,"facts":facts,
                    "recomputed_ratios":len(ratio_keys),"recomputed_sessions":sum(sessions.values()),
                    "recomputed_by_symbol":sessions,"screen_rebuilt":refresh,"requests":0,
                    "findings":dict(findings),"review_queue":[out["statement_findings"],out["market_findings"]]}
        except (ValueError, TypeError, KeyError, OSError, ImportError, AssertionError) as exc:
            return {"status":"REVIEW_REQUIRED","error":str(exc),"error_type":type(exc).__name__,
                    "last_good":prev.get("manifest_sha256"),"requests":0}

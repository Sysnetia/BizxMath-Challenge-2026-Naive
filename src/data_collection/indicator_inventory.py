"""Build the review inventory from published outputs and the frozen Phase 2 audit."""

import csv
import hashlib
import json
import re
from collections import defaultdict
from datetime import date

from .macro_collector import DATA, expected_periods, indicator_catalog, save_csv
from .sustainability import MONITOR_CREDIT, read_csv
from . import nso_yearbook


# One target per economic concept. Keep different comparison bases separate.
# The last element identifies recurring production at the requested frequency.
TARGETS = {
    "fx": ("Daily VND per USD", "D", "FX exposure and currency liquidity", "usd_vnd_norges_cross_mid_d"),
    "interbank": ("Overnight interbank rate", "D", "Marginal interbank funding cost", ""),
    "policy": ("Effective refinancing policy rate", "event", "Monetary policy transmission", ""),
    "deposit_rate": ("Monthly deposit rates", "M", "Cost of customer funding", ""),
    "lending": ("Monthly lending rate", "M", "Loan pricing and interest margins", ""),
    "loans": ("System credit balance", "M/Q", "Size of the loan book", ""),
    "credit_yoy": ("System credit growth YoY", "M/Q", "Year-on-year loan demand", ""),
    "credit_ytd": ("System credit growth YTD", "M/Q", "Progress since December", ""),
    "household": ("Household deposit balance", "M/Q", "Stability of retail funding", ""),
    "organization": ("Economic organization deposits", "M/Q", "Corporate liquidity and funding mix", ""),
    "m2": ("SBV M2 level", "M", "National monetary liquidity", ""),
    "cpi": ("Consumer price index", "M", "Inflation and purchasing power", "cpi_index_nsa_m"),
    "cpi_mom": ("Unadjusted CPI growth MoM", "M", "Short-term price pressure", "cpi_growth_mom_nsa_m"),
    "cpi_yoy": ("Unadjusted CPI growth YoY", "M", "Annual inflation pressure", "cpi_growth_yoy_nsa_m"),
    "gdp": ("Real GDP", "Q", "Economic activity underlying credit demand", "gdp_real_sa_million_vnd_q"),
    "gdp_growth": ("Real GDP growth", "Q", "Business cycle and credit quality", "gdp_real_growth_yoy_sa_q"),
    "npl": ("Gross NPL ratio, deposit takers", "Q/A", "Asset quality in the FSI reporting population", "banking_npl_gross_pct_a"),
}
FAMILIES = (
    ("interbank", "interbank"), ("refinancing|rediscount|facility_rate", "policy"),
    ("interest_rate_a|deposit_rate|sbv_deposit_vnd", "deposit_rate"),
    ("usd_vnd", "fx"), ("household", "household"), ("organization", "organization"),
    ("means_of_payment", "m2"), ("credit.*yoy", "credit_yoy"),
    ("credit.*ytd", "credit_ytd"), ("credit.*stock", "loans"), ("npl", "npl"),
    ("cpi.*mom", "cpi_mom"), ("cpi.*yoy|inflation_cpi", "cpi_yoy"), ("cpi_index", "cpi"),
    ("gdp_real.*growth|gdp_real_yoy", "gdp_growth"), ("gdp_real", "gdp"),
)
SUPPORT = {
    "assets": "System scale and financial leverage", "merchandise": "Trade finance and FX demand",
    "goods": "Trade finance and FX demand", "iip": "Industrial borrowers and loan demand",
    "retail": "Consumption and household loan demand", "disbursed": "Realized foreign investment",
    "registered": "Investment commitments", "nominal": "Nominal size of the economy",
    "deposits": "Total funding across depositors", "broad_money": "Monetary liquidity in the stated definition",
    "car": "System capital buffer", "liquidity": "System liquidity and resilience",
}
FREQ_ORDER = {k: i for i, k in enumerate(("second", "minute", "hour", "D", "W", "M", "M/Q", "Q", "Q/A", "A", "event"))}
SOURCE_GAPS = {
    "fx": "SBV central parity archive/API access unverified; no Vietnamese daily series in tested BIS flow",
    "interbank": "SBV daily overnight rates: historical machine endpoint and reuse rights unverified",
    "policy": "SBV JSON: effective-date chain and decision versions need validation",
    "deposit_rate": "Monthly SBV reports identify tenure bands; automated document rights pending",
    "lending": "WDI/IFS lending rate is annual. Monthly SBV report access and permissions pending",
    "loans": "SBV JSON: filter dates and competing monthly credit balances need validation",
    "credit_yoy": "SBV JSON: exact prior-year monthly stock must have a compatible definition and validated version",
    "credit_ytd": "SBV JSON: use the published comparison with the prior December",
    "household": "SBV household deposits: revised monthly definition; automated access and reuse pending",
    "organization": "SBV enterprise deposits: revised monthly definition; automated access and reuse pending",
    "m2": "SBV total means of payment: dataset-specific automated access and rights unresolved",
}

# Preferred source for each banking target, including goals without a validated observation.
SBV_DATASETS = {
    "fx": "1", "interbank": "404", "policy": "403", "deposit_rate": "23", "lending": "23",
    "loans": "382", "credit_yoy": "382", "credit_ytd": "382", "household": "354",
    "organization": "354", "m2": "353", "npl": "363",
}


def group(code):
    if code == "lending_interest_rate_a":
        return "lending"
    return next((name for pattern, name in FAMILIES if re.search(pattern, code)), "")


def collect(path):
    result = defaultdict(list)
    if not path.exists():
        return result
    with path.open(encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            result[row["code"]].append(row)
    return result


def verified_cloud_views(data):
    """Match current local views to the bytes actually restored from the named snapshot."""
    receipt = data / "metadata/azure_publication.json"
    if not receipt.is_file():
        return {}
    publication = json.loads(receipt.read_bytes())
    snapshot = publication["snapshot_sha256"]
    if not re.fullmatch(r"[0-9a-f]{64}", snapshot) or not publication["restore_verified_at"]:
        raise ValueError("Invalid verified Azure publication")
    matches = {}
    for layer in ("mvp", "supporting"):
        path = data / "processed" / f"{layer}_observations.csv"
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == publication["views"][layer]["sha256"]:
            matches[layer] = publication["views"][layer]["sha256"]
    return matches


def build(data=DATA, today=None):
    today = today or date.today()
    # The historical inventory needs definitions and coverage, not private economic values.
    with (DATA / "legacy/phase2/metadata/indicator_baseline.csv").open(encoding="utf8", newline="") as stream:
        old = {row["code"]: row for row in csv.DictReader(stream)}
    api = collect(data / "processed/macro_observations.csv")
    pdf = collect(data / "processed/report_extracted_facts.csv")
    catalog = indicator_catalog()
    audits = {r["code"]: r for r in read_csv(data / "metadata/series_freshness.csv")}
    cloud_views = verified_cloud_views(data)
    replays = {r["code"]: r for r in read_csv(data / "metadata/update_replay.csv")}
    registry_path = data / "metadata/source_review.json"
    registry = json.loads((registry_path if registry_path.is_file() else DATA / "metadata/source_review.json").read_bytes())
    goals = {"target_" + k: k for k, v in TARGETS.items()
             if audits.get(v[3], {}).get("dataset") != "mvp"}
    # P1 research gaps with no baseline series.
    extra = {"system_car": "System capital adequacy", "system_liquidity": "System liquid assets ratio"}
    inventory = []
    annual_alternatives = defaultdict(list)
    for c in pdf:
        if c in nso_yearbook.SERIES and audits.get(c, {}).get("dataset") == "mvp":
            annual_alternatives[nso_yearbook.SERIES[c]["target"]].append(c)
    for code in sorted(old.keys() | api.keys() | pdf.keys() | goals.keys() | extra.keys() | audits.keys()):
        history = old.get(code, {})
        obs = api.get(code) or pdf.get(code, [])
        sample = obs[0] if obs else history
        yb = nso_yearbook.SERIES.get(code)
        target = yb["target"] if yb else goals.get(code, group(code))
        if target not in TARGETS:
            target = ""
        title, desired, purpose, primary = TARGETS.get(target, ("", "", "", ""))
        goal = code in goals
        is_pdf = code in pdf
        spec = yb or catalog.get(code, {})
        freq = sample.get("frequency", desired or "Q")
        method = sample.get("extraction_method", "") if obs else ""
        source = "NSO" if yb else sample.get("source") or ("World Bank OKR" if is_pdf else "SBV / IMF candidate")
        name = title if goal else (spec.get("definition") or history.get("definition")
                                   or extra.get(code) or code.replace("_", " "))
        purpose = purpose or next((v for k, v in SUPPORT.items() if k in code), "Retain reporting scope for comparison")
        on_target_frequency = freq in desired.split("/")
        secondary = (("interbank" in code and "overnight" not in code)
                     or ("policy" == target and "refinancing" not in code))
        priority = "P0" if goal or code == primary or is_pdf or (target and on_target_frequency and not secondary) else "P1"
        if (freq == "A" and priority != "P0" and code not in
                {"lending_interest_rate_a", "deposit_interest_rate_a", "gdp_nominal_vnd_a"}
                or "legacy" in code or "registered" in code):
            priority = "P2"
        dates = sorted({r["period"] for r in obs})
        url = spec.get("endpoint") or sample.get("source_url", "")
        if goal or code in extra:
            url = "https://www.imf.org/en/Resource-Pages/IMF-API" if code in extra else "https://www.sbv.gov.vn/"
        decision = ("Accepted — Automated Periodic PDF Extraction" if is_pdf else
                    "Accepted — Automated Derived Indicator" if method in {"api_growth", "api_cross_rate"} else
                    "Accepted — Automated API" if obs else "Blocked — Data Rights" if goal or code in extra else
                    history.get("audit_classification", "Legacy — Manual Transcription"))
        blocker = "" if obs else ("No cleared recurring API/PDF workflow at target frequency"
                                  if goal or code in extra else "Transcribed ledger or unsupported publication")
        if goal:
            blocker = SOURCE_GAPS.get(target, blocker)
        if is_pdf:
            blocker = "Only explicitly dated narrative observations in eligible editions; irregular monthly coverage"
        elif obs and target and code != primary:
            blocker = "Alternative frequency, seasonal treatment or reporting scope"
        missing = (sorted(p for p in set(expected_periods(freq, today, int(dates[0][:4]))) - set(dates) if p >= dates[0])
                   if obs and freq in ("A","Q","M")
                   else [])
        auto = "Yes" if obs else "No"
        reviewed = bool(history and code not in api and not is_pdf)
        pdf_lags = [(int(r["publication_date"][:4])-int(r["period"][:4]))*12
                    +int(r["publication_date"][5:7])-(12 if freq=="A" else int(r["period"][5:7]))
                    for r in obs if len(r["publication_date"]) >= 7] if is_pdf else []
        cadence = {"D": 5, "event": 4, "M": 4, "Q": 3, "A": 2}.get(freq, 1)
        if not obs or is_pdf or int(dates[-1][:4]) < today.year - 1:
            cadence = 1  # no regular deliveries, irregular report mentions or stale vintage
        history_span = int(dates[-1][:4]) - int(dates[0][:4]) + 1 if dates else 0
        completeness = len(dates) / max(1, len(dates) + len(missing))
        history_score = 5 if history_span >= 8 and completeness >= 0.8 else 3 if history_span >= 3 else 1
        score_parts = (5 if target else 3, cadence, 5 if obs else 1, history_score)
        weighted = sum(x*w for x,w in zip(score_parts,(40,25,20,15)))/5
        report_family = {"NSO_YEARBOOK": "Statistical Yearbook", "SBV annual reports": "SBV annual reports",
                         "SBV decisions": "Policy decisions / announcements", "NSO economic releases": "Socioeconomic releases"}
        inventory.append({
            "Indicator Code": code, "Indicator Name": name, "Category": target or "supporting",
            "Priority": priority, "Use in MVP": "Yes" if obs else "Conditional" if goal else "No",
            "Selection Reason": purpose, "Audit classification": decision, "Target family": target,
            "At target cadence": "Yes" if obs and code == primary else "No",
            "Current Frequency": freq if obs or history else "", "Target Frequency": desired or freq,
            "Publication Frequency": spec.get("publication_frequency") or ("Generally semiannual" if is_pdf else
                "Source database releases vary" if obs else "On change" if freq == "event" else "Unverified"),
            "Reporting Lag": "Per-observation release dates unavailable" if code in api else
                f"{min(pdf_lags)}–{max(pdf_lags)} months (edition minus observation month)" if pdf_lags else "Unverified",
            "Source": source, "Source URL": url, "Report Series": "Taking Stock" if is_pdf else report_family.get(source, ""),
            "Source Format": "PDF" if is_pdf else "API" if obs else "Rejected / pending",
            "Periodic Source": auto if obs else "Unverified", "Collection Method": "Norges Bank SDMX REST" if method == "api_cross_rate" else "WB OKR" if is_pdf else
                "Indicators API v2" if obs else "Archive only" if history else "Disabled",
            "Extraction Method": method, "Python Extraction": auto, "Manual Transcription": "Legacy only" if reviewed else "No",
            "Auto Discovery": auto, "Auto Download": auto, "Auto Extraction": auto, "Auto Update": auto,
            "Human Review": "Ambiguous candidates held" if is_pdf else "Exception only" if obs else "Required",
            "End-to-End Automation": auto, "Reproducible": auto, "First Period": dates[0] if dates else "",
            "Latest Period": dates[-1] if dates else "", "Observation Count": len(obs),
            "Missing Periods": f"Paired source fixing days from {dates[0]}; see macro_coverage.csv for unmatched dates"
                               if method == "api_cross_rate" else " ".join(missing) if obs else "No production coverage",
            "Rights Status": "Item CC BY" if is_pdf else spec.get("license", "Not cleared for this production workflow"),
            "Source Accepted": auto,
            "Production Eligible": auto,
            "Local Storage": "data/processed/report_extracted_facts.csv" if is_pdf else
                "data/processed/macro_observations.csv" if obs else "data/legacy/phase2" if history else "",
            "Azure Status": "Eligible for dry-run" if obs else "Excluded",
            "Blocker": blocker, "Baseline rows": int(history.get("observations", 0)),
            "Baseline first": history.get("first_period", ""),
            "Baseline latest": history.get("last_period", ""), "Design score /100": weighted,
            "Scores relevance/frequency/automation/history": "/".join(map(str,score_parts)),
        })
        row = inventory[-1]
        audit = audits.get(code, {})
        status = audit.get("sustainability_status", "BLOCKED" if goal or code in extra else "UNVERIFIED")
        eligible = audit.get("dataset") == "mvp"
        delayed = status == "DELAYED"
        in_mvp = "Conditional" if eligible and delayed else "Yes" if eligible else "No"
        proof = audit.get("evidence") or blocker
        row.update({
            "Indicator": name, "Observation Frequency": row["Current Frequency"] or row["Target Frequency"],
            "Update Frequency": "Daily local poll if running" if code in api else
                                "Weekly local discovery if running" if is_pdf else "Disabled",
            "Earliest Period": row["First Period"], "Sustainability Status": status,
            "Freshness Status": audit.get("freshness_status", "Unverified"),
            "Future Update Feasibility": "Supported subject to observed lag" if eligible else
                                         "Polling enabled; future observations uncertain" if obs else "Blocked",
            "Sustainability Evidence": proof, "New Edition Tested": replays.get(code, {}).get("result",
                "Taking Stock later editions: historical regression only" if is_pdf else "No"),
            "Use in MVP": in_mvp, "Sufficient for MVP": in_mvp,
            "Sufficient for Statistical Analysis": ("Descriptive analysis within recorded span" if eligible and
                len(dates) >= {"A": 10, "Q": 12, "M": 36, "D": 252}.get(freq, 1) else
                "Short sample for descriptive analysis" if eligible else
                "Historical comparison only" if obs and not is_pdf else "Insufficient"),
            "Production Eligible": "Yes" if eligible else "No",
            "Selection Reason": purpose + ". " + proof,
            "Next Action": ("Monitor quarterly or monthly lag and newer editions" if delayed else
                "Monitor new observations and revisions" if eligible else "Review next eligible releases"
                if obs else blocker or "Review an eligible API or periodic PDF"),
        })
        if obs:
            row["At target cadence"] = "Yes" if eligible and code == primary else "No"
            layer = audit.get("dataset", "supporting")
            row["Local Storage"] = f"data/processed/{layer}_observations.csv"
            row["Azure Status"] = (f"Restore verified: {layer} CSV SHA-256 {cloud_views[layer]}"
                                   if layer in cloud_views else "Current view awaiting verified Azure publication")
            row["Audit classification"] = decision if eligible else f"Supporting — {status}"
            if not eligible:
                row["Blocker"] = proof
        if audit:
            row["Publication Frequency"] = audit["expected_publication_frequency"]
            if is_pdf:
                row["Missing Periods"] = "Irregular report mentions, expected observation calendar unverified"
            if not is_pdf:
                row["Reporting Lag"] = audit["expected_reporting_lag"]
            if not is_pdf and method != "api_cross_rate":
                row["Missing Periods"] = audit["missing_periods"]
        if eligible and delayed:
            row["Blocker"] = f"Latest period {dates[-1]}, {audit['age_days_from_period_end']} days since period end at audit."
        if goal and target in SBV_DATASETS:
            ds = SBV_DATASETS[target]
            is_pdf_source = ds == "23"
            channel = "sbv_periodic_pdf" if is_pdf_source else "sbv_public_export"
            review = registry[channel]["dataset_reviews"][ds]
            grant = review["purposes"]["historical_backfill"]["status"]
            row.update({"Source": "SBV", "Source URL": review["source_url"],
                        "Source Format": "Official periodic PDF" if is_pdf_source else "Official JSON export",
                        "Collection Method": "Official PDF download" if is_pdf_source else "Public JSON download via Playwright",
                        "Rights Status": review["purposes"]["small_scale_research"]["status"],
                        "Blocker": f"Publisher historical-use status: {grant}. Periodic production access requires clearance. " + review["semantics"],
                        "Sustainability Evidence": "See dataset-specific review in source_review.json.",
                        "Next Action": "Resolve the recorded access and field-level conditions before publication."})
        if code == MONITOR_CREDIT:
            row.update({"Indicator": "System credit growth YoY in Macro Monitoring",
                        "Indicator Name": "System credit growth YoY in Macro Monitoring",
                        "Source": "World Bank (underlying credit data attributed to SBV)", "Report Series": "Viet Nam Macro Monitoring",
                        "Source Format": "PDF", "Current Frequency": "M", "Observation Frequency": "M",
                        "Update Frequency": "Weekly document discovery if running", "Collection Method": "WDS/OKR discovery",
                        "Source URL": audit.get("evidence_url", ""), "Auto Discovery": "Yes",
                        "Auto Download": "Item CC BY only", "Manual Transcription": "No",
                        "New Edition Tested": "December 2022 original: held-out rights screen only",
                        "Rights Status": "Underlying banking statistics unverified", "Blocker": proof})
        if yb and obs:
            issues = sorted({r["document_id"] for r in obs})
            replay = ("2024 rule read the held-out 2025 publication unchanged" if code in
                      ("nso_yb_loan_rate_low_a", "nso_yb_loan_rate_high_a") else
                      "Extracted from " + ", ".join(issues))
            row.update({"Report Series": "Viet Nam Statistical Yearbook", "Collection Method": "Official NSO edition discovery",
                        "Missing Periods": audit.get("missing_periods", ""), "Rights Status": "NSO open data, attribution required",
                        "New Edition Tested": replay, "Priority": "P1", "At target cadence": "No",
                        "Blocker": ("Annual observations. Target frequency: " + desired if eligible and desired else proof),
                        "Next Action": "Retain published annual observations and their provenance."})
        if goal and target in annual_alternatives:
            row["Source Accepted"] = "Annual fallback: " + ", ".join(sorted(annual_alternatives[target]))
    coverage = list(read_csv(data / "metadata/sbv_research_coverage.csv"))
    if coverage:
        for c in coverage:
            ds = c["dataset_id"]
            code = c["code"]
            # Match the requested economic concept, not all fields from a related dataset.
            target = {
                "sbv_fx_central_d":"fx", "sbv_policy_rate_event_lai_suat_tai_cap_von":"policy",
                "sbv_interbank_rate_d_qua_dem":"interbank", "sbv_npl_q":"npl",
                "sbv_credit_stock_m":"loans", "sbv_credit_growth_ytd_m":"credit_ytd",
                "sbv_credit_growth_yoy_m":"credit_yoy",
            }.get(code, "")
            for prefix, family_name in (
                    ("sbv_m2_m_", "m2"), ("sbv_deposits_households_m_", "household"),
                    ("sbv_deposits_organizations_m_", "organization"),
                    ("sbv_pdf_deposit_", "deposit_rate"), ("sbv_pdf_lending_", "lending")):
                if code.startswith(prefix):
                    target = family_name
                    break
            is_document = ds in ("22","23")
            src = registry["sbv_periodic_pdf" if is_document else "sbv_public_export"]["dataset_reviews"][ds]
            name = " · ".join(v for v in (c["field"],c["dimension"],c["methodology"]) if v)
            r = dict.fromkeys(inventory[0],"")
            r.update({"Indicator Code":code,"Indicator Name":name,"Indicator":name,
                "Category":"SBV research","Target family":target,"Priority":"P0" if target or ds == "363" else "P1",
                "At target cadence":"No","Use in MVP":"No","Source Accepted":"Research only",
                "Production Eligible":"No","Sufficient for MVP":"No","Source":"SBV",
                "Source URL":src["source_url"],"Source Format":c["format"],
                "Audit classification":c["source_status"],"Selection Reason":src["semantics"],
                "Current Frequency":c["frequency"],"Observation Frequency":c["frequency"],
                "Target Frequency":TARGETS[target][1] if target else "","First Period":c["first_period"],
                "Earliest Period":c["first_period"],"Latest Period":c["latest_period"],
                "Observation Count":int(c["observation_count"]),"Missing Periods":
                "Unverified calendar" if c["missing_periods"]=="null" else c["missing_periods"]+" (within collected span)",
                "Collection Method":"Publisher's PDF item" if is_document else "Public JSON download via Playwright",
                "Extraction Method":"Native PDF text/table" if is_document else "Python JSON ledger",
                "Python Extraction":"Yes","Manual Transcription":"No","Auto Download":"On-demand local research",
                "Auto Update":"No","End-to-End Automation":"No","Reproducible":"From archived originals",
                "Rights Status":src["purposes"]["small_scale_research"]["status"],
                "Update Frequency":"Disabled for production","Human Review":"Required",
                "Sustainability Status":c["sustainability_status"],"Freshness Status":c["freshness_status"],
                "Future Update Feasibility":"Collection demonstrated; recurring coverage unverified",
                "New Edition Tested":"See local receipts and validation ledger",
                "Sufficient for Statistical Analysis":"Use series coverage and field-level review","Azure Status":"Excluded research facts",
                "Local Storage":"data/raw/sbv_pdf_research" if is_document else f"data/raw/sbv_exports/research/{ds}",
                "Next Action":"Validate definition, continuity and purpose-specific rights",
                "Blocker":src["semantics"]+" "+c["query_issues"], "Baseline rows":0})
            r["Publication Frequency"], r["Reporting Lag"] = {
                "1": ("Daily", "Before 09:00 on effective day"),
                "403": ("On policy change", "Within one working day of issue"),
                "404": ("Daily", "Before 09:00 on second working day after transaction"),
                "22": ("Weekly", "Second working day of the next week"),
                "23": ("Monthly", "Within 10 days after month end"),
                "363": ("Quarterly", "Within 45 days after quarter end"),
            }.get(ds, ("Monthly", "Within 45 days after month end"))
            if ds == "22":
                r.update({"Auto Download": "No", "Future Update Feasibility": "Historical reference only",
                          "Next Action": "Preserve the existing original and replay evidence",
                          "Blocker": "Collection retired. Dataset 404 is the selected interbank source."})
            inventory.append(r)
    runtime = data / "raw/macro/series_state.json"
    states = json.loads(runtime.read_bytes()) if runtime.exists() else {}
    report_runtime = data / "raw/reports/series_state.json"
    if report_runtime.is_file():
        states.update(json.loads(report_runtime.read_bytes()))
    for r in inventory:
        code = r["Indicator Code"]
        observed = code in api or code in pdf
        interval = states.get(code, {}).get("poll_interval_days")
        r["Collection Frequency"] = (f"Every {interval} day(s) while local runner operates" if interval else
                                     r["Update Frequency"] if observed else "No recurring collection")
        if code in pdf or code == MONITOR_CREDIT:
            r.update({"Collection Frequency": "No recurring collection", "Auto Discovery": "No",
                      "Auto Download": "No", "Auto Update": "No", "End-to-End Automation": "No",
                      "Future Update Feasibility": "Existing editions available for local replay",
                      "Next Action": "Retain archived originals, published observations and provenance"})
        if interval and r["Current Frequency"] == "D":
            r["Collection Frequency"] = "Norwegian FX: weekday checks at 22:15 ICT except 24 December while local runner operates"
        r["Actual Update Frequency"] = ("Not measured across independent publication cycles" if observed else
                                        "No production updates")
        detections = states.get(code, {}).get("release_detections", {})
        if detections.get("days",0) > 1:
            days = (date.fromisoformat(detections["last"]) - date.fromisoformat(detections["first"])).days
            r["Actual Update Frequency"] = f"{days / (detections['days'] - 1):.1f} days between observed releases on average"
        if code in pdf or code == MONITOR_CREDIT:
            r["Actual Update Frequency"] = "Collection retired; archived editions only"
        if code in {"nso_yb_funding_growth_yoy_a", "system_funding_mobilized_ytd_as_of_d"}:
            r.update({"Priority": "Archived", "Selection Reason": "Total mobilized funding growth retired from scope",
                      "Next Action": "Retain previously collected evidence for historical replay"})
        r["Update Frequency"] = r["Actual Update Frequency"]
    return sorted(inventory,key=lambda r:(FREQ_ORDER.get(r["Current Frequency"] or r["Target Frequency"],99),r["Indicator Code"]))


def publish_inventory(data=DATA):
    from .historical_coverage import publish
    rows = build(data)
    coverage = publish(data, rows)
    for row, details in zip(rows, coverage, strict=True):
        row.update({k:v for k,v in details.items() if k not in row})
    save_csv(data / "metadata/indicator_inventory.csv", rows[0].keys(), rows)


def main():
    publish_inventory()


if __name__ == "__main__":
    main()

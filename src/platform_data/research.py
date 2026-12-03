"""Authenticated local projection of a version-pinned financial team handoff."""
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import statistics
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from src.preprocessing.bank_benchmarks import BANKS, DENOMINATORS, aggregate_benchmarks
from src.preprocessing.financial_workflow import FILES, VERSION as HANDOFF_VERSION
from .db import connection

from .private_store import DB_NAME
SCHEMA = Path(__file__).with_name("research_schema.sql")
VERSION = 2
DATASETS = {"financials", "ratios", "prices", "valuations", "shares", "actions", "benchmarks", "valuation-windows"}
ALIASES = {"quotes": "prices", "reports": "financials"}
TABLES = ("research_values", "research_sources", "research_screen_periods", "research_reports", "research_benchmarks")
UNVERIFIED = "scope_unverified"
RATIO_FIELDS = {
    "roe": ("pat", "equity", "-equity"), "roa": ("pat", "assets", "-assets"),
    "npl": ("npl", "loans"), "casa": ("casa", "deposits"), "cir": ("opex", "toi"),
    "npl_coverage": ("provision", "npl"), "ldr": ("loans", "deposits"),
    "asset_growth": ("assets", "-assets"), "credit_growth": ("loans", "-loans"),
    "deposit_growth": ("deposits", "-deposits"), "pat_growth": ("pat", "-pat"),
    "nim": ("nii", "average_earning_assets"), "nim_reported": (),
}


def compact(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def checked(path, sha):
    if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("Invalid handoff object identity")
    body = path.read_bytes()
    if digest(body) != sha:
        raise ValueError("Handoff checksum mismatch")
    return body


def csv_rows(body):
    return csv.DictReader(io.StringIO(body.decode("utf-8-sig"), newline=""))


def _controlled(data, relative):
    root = Path(data).resolve()
    path = root / relative
    if path.resolve() != path:
        raise ValueError("Private data path contains a redirected component")
    return path


def _approval(data):
    receipt = json.loads(_controlled(data, "raw/financials/internal_display_grant.json").read_bytes())
    directory = _controlled(data, "raw/pipeline/financial")
    manifest = json.loads((directory / "current.json").read_bytes())
    pin = receipt["manifest_sha256"]
    if (receipt["version"] != 1 or receipt["status"] != "approved" or receipt["audience"] != "authenticated_team"
            or receipt["permitted_use"] != "internal_display" or not receipt.get("evidence")
            or date.fromisoformat(receipt["reviewed_at"]) > date.today()
            or receipt.get("revoked_at") or not receipt["datasets"] or not set(receipt["datasets"]) <= DATASETS):
        raise ValueError("Internal display receipt inactive")
    if receipt.get("valid_until"):
        until = datetime.fromisoformat(receipt["valid_until"])
        if until.tzinfo is None or until <= datetime.now(timezone.utc):
            raise ValueError("Expired or ambiguous internal display receipt")
    if (manifest.pop("manifest_sha256") != pin or digest(compact(manifest).encode()) != pin
            or manifest["version"] != HANDOFF_VERSION or manifest["layer"] != "quarantined_team_handoff"
            or manifest["approved_for_platform"] is not False or manifest["rights"] != "PUBLICATION_UNVERIFIED"):
        raise ValueError("Grant does not match the current reviewed team handoff")
    auth = digest(compact([VERSION, receipt]).encode())
    return auth, manifest, set(receipt["datasets"])


def can_read(db, data_dir, resource=None):
    """Recheck the edition, audience, allowed resource and receipt on each authenticated read."""
    try:
        auth, _, allowed = _approval(data_dir)
        row = db.execute("SELECT authorization FROM research_runs ORDER BY seq DESC LIMIT 1").fetchone()
        if not row or row[0] != auth:
            return False
        if resource in ("screener", "compare"):
            return bool(allowed & {"prices", "ratios", "valuations", "shares"})
        if resource == "financial-quality":
            return bool(allowed - {"benchmarks"})
        return resource in (None, "release", "events") or ALIASES.get(resource, resource) in allowed
    except (OSError, KeyError, ValueError, TypeError, sqlite3.Error):
        return False


def _number(value):
    if value in ("", None):
        return None
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Nonfinite handoff value")
    return result


def _source_url(text):
    for url in (text or "").split(" | "):
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            continue
        if any(key.casefold() in {"token", "access_token", "refresh_token", "sig", "signature", "key", "password"}
               for key, _ in parse_qsl(parts.query)):
            continue
        return url
    return None


class Projection:
    def __init__(self, db, allowed):
        self.db = db
        self.allowed = allowed
        self.sources = {}
        self.source_hashes = {}
        self.pending = []
        self.count = 0

    def source(self, sha, name, url=None, **context):
        url = _source_url(url)
        info = compact([{"sha256": sha, "source": name, **{k: v for k, v in context.items() if v not in ("", None)}}])
        key = (sha, url, info)
        if key not in self.sources:
            self.sources[key] = self.db.execute("INSERT INTO research_sources(source_sha256,source_url,sources_json) VALUES(?,?,?)", key).lastrowid
            self.source_hashes[self.sources[key]] = digest(compact(key).encode())
        return self.sources[key]

    def add(self, resource, symbol, code, period, scope, definition, value, unit, src, published=None, reason=None):
        if ALIASES.get(resource, resource) not in self.allowed:
            return None
        if symbol not in BANKS:
            raise ValueError("Unknown bank in handoff")
        value = _number(value)
        if (value is None) != bool(reason):
            raise ValueError(f"Missing reason/value mismatch in {resource}/{code}")
        key = (resource, symbol, code, period, scope, definition)
        sha = digest(compact([*key, value, reason, self.source_hashes[src], published]).encode())
        self.pending.append((*key, value, unit, reason, src, published or None, sha))
        self.count += 1
        if len(self.pending) >= 4096:
            self.flush()
        return sha

    def flush(self):
        self.db.executemany("INSERT INTO research_values VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", self.pending)
        self.pending.clear()


def _scope(entry):
    if not entry:
        return UNVERIFIED
    scopes = {"Hợp nhất": "consolidated", "Riêng lẻ": "standalone"}
    if entry.get("scope"):
        return scopes.get(entry["scope"], UNVERIFIED)
    # Only explicit reporting scope in each originating document title is admissible.
    def title_scope(locator):
        name = Path(locator["document"]).name.casefold()
        name = "".join(c for c in unicodedata.normalize("NFD", name) if c.isalpha())
        if "hopnhat" in name or "consolidated" in name:
            return "consolidated"
        if "riengle" in name or "standalone" in name:
            return "standalone"
        return UNVERIFIED
    evidence = {title_scope(x) for x in entry.get("inputs", [])}
    return evidence.pop() if len(evidence) == 1 else UNVERIFIED


def _financials(p, m, objects, inputs):
    totals, scopes, findings, contracts = {}, {}, {}, []
    out, hashes = m["outputs"], m["input_sha256"]
    lineage = {(r["symbol"], str(r["fiscal_year"]), r["field"]): r for r in json.loads(objects["statement_lineage"])}
    for r in json.loads(objects["statement_findings"]):
        findings[r["symbol"], str(r["fiscal_year"]), r["field"]] = r["rule"].lower()
    disclosures = {(r["symbol"], r["fiscal_year"]): r for r in csv_rows(inputs["disclosures"])}
    for (symbol, period), event in disclosures.items():
        publication = date.fromisoformat(event["publication_date"])
        if symbol not in BANKS or publication.year <= int(period):
            raise ValueError("Invalid annual disclosure date")
        url = _source_url(event["report_url"])
        if "financials" in p.allowed and url:
            p.db.execute("INSERT INTO research_reports VALUES(?,?,?,?,?,?,?,?,?,?)",
                         (f"team-disclosure-{symbol}-{period}", hashes["disclosures"], f"{symbol} · BCTC {period}",
                          symbol, "issuer_disclosure_reference", period, publication.isoformat(), url,
                          "authenticated_team_reference_only", symbol))
    for row in csv_rows(objects["clean_statements"]):
        symbol, period = row.pop("symbol"), row.pop("fiscal_year")
        event = disclosures.get((symbol, period), {})
        published = event.get("publication_date")
        for code, raw in row.items():
            key = (symbol, period, code)
            evidence = lineage.get(key, {})
            scope = scopes[key] = _scope(evidence)
            totals[key] = _number(raw)
            if raw and not evidence:
                raise ValueError("Statement value lacks handoff lineage")
            locators = [{k: i[k] for k in ("field", "table", "line", "lookup_row")} for i in evidence.get("inputs", [])]
            src = p.source(out["clean_statements"], "team_annual_workbook", evidence.get("document"),
                           workbook_sha256=hashes["workbook"], lineage_sha256=out["statement_lineage"],
                           cell=evidence.get("cell"), method=evidence.get("method"), locators=locators)
            p.add("financials", symbol, code, period, scope, "team_workbook_v3", raw, "million_VND", src,
                  published, None if raw else findings.get(key, "missing_workbook_cell"))
    # Some handoffs supply exceptional opening balances. Without matching statement scope,
    # they may support a reported handoff ratio but cannot qualify that bank for a benchmark.
    overrides = {(r["symbol"], r["fiscal_year"], r["field"]) for r in csv_rows(inputs["opening"])}
    published_by_ref = {}
    for name in sorted(k for k in objects if k.startswith("ratios/")):
        _, symbol, period = name.split("/")
        rows = list(csv_rows(objects[name]))
        if len(rows) != 1 or (rows[0]["symbol"], rows[0]["fiscal_year"]) != (symbol, period):
            raise ValueError("Ratio partition differs from its declared identity")
        row = rows[0]
        event = disclosures.get((symbol, period), {})
        for code, fields in RATIO_FIELDS.items():
            col = ("loan_growth" if code == "credit_growth" else code) + "_pct"
            val = _number(row[col])
            keys = [(symbol, str(int(period)-1) if f.startswith("-") else period, f.lstrip("-")) for f in fields]
            basis_scopes = {scopes.get(k, UNVERIFIED) for k in keys}
            if any((symbol, period, f[1:]) in overrides for f in fields if f.startswith("-")):
                basis_scopes.add(UNVERIFIED)
            scope = next(iter(basis_scopes)) if len(basis_scopes) == 1 else UNVERIFIED
            src = p.source(out[name], "team_annual_ratios", row["nim_reported_source"] if code == "nim_reported" else None,
                           input_partition=m["ratio_inputs"][name], fields=fields, statement_sha256=out["clean_statements"])
            reason = {"nim": "average_earning_assets_missing", "nim_reported": "reported_nim_missing"}.get(code, "missing_or_invalid_input")
            result = p.add("ratios", symbol, code, period, scope, "team_annual_v3", val, "%", src,
                           event.get("publication_date"), reason if val is None else None)
            metric = code.upper()
            if "benchmarks" not in p.allowed or metric not in DENOMINATORS or val is None or scope == UNVERIFIED:
                continue
            values = [totals[k] for k in keys]
            if any(v is None for v in values):
                continue
            num, den = values[0], values[1]
            if metric in ("ROA", "ROE"):
                den = (den + values[2])/2
            elif metric.endswith("_GROWTH"):
                num -= den
            elif metric in ("CASA", "CIR", "NPL"):
                num = abs(num)
            if den <= 0 or not math.isclose(val, 100*num/den, abs_tol=1e-7):
                raise ValueError("Benchmark ratio differs from its same-scope inputs")
            ref = result or digest(compact([out[name], code, scope]).encode())
            published_by_ref[ref] = event.get("publication_date")
            basis = "yoy" if metric.endswith("_GROWTH") else ("end" if metric in ("NPL", "CASA") else "fy")
            contracts.append(dict(bank=symbol, indicator_code=metric, period=period, basis=basis, statement_scope=scope,
                                  definition_id="team_annual_v3", value_pct=val, denominator_type=DENOMINATORS[metric],
                                  denominator_vnd_bn=den/1000, input_ref=ref, usage_status="local_research_only"))
    for r in aggregate_benchmarks(contracts, local_research=True):
        refs = r["input_refs"]
        dates = [published_by_ref[v] for v in refs.values()]
        p.db.execute("INSERT INTO research_benchmarks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            r["indicator_code"], r["period"], r["statement_scope"], r["method"], r["basis"], r["definition_id"],
            r["unit"], r["value"], r["n_valid"], compact(r["sample_banks"]), max(dates) if all(dates) else None,
            digest(compact(refs).encode()), "authenticated_team_local_only", compact(refs)))
    return disclosures
def _windows(p, symbol, cutoff, sessions, source_sha):
    end = date.fromisoformat(cutoff)
    for years in (1, 3, 5, 10):
        # Feb 29 maps to the last day of February in a non-leap comparison year.
        try:
            start = end.replace(year=end.year-years)
        except ValueError:
            start = end.replace(year=end.year-years, day=28)
        priced = [r for r in sessions if start.isoformat() <= r["price_date"] <= cutoff]
        for code in ("pb", "pe"):
            valid = [(r["price_date"], float(r[code])) for r in priced if r[code]]
            status = ("full_observed_price_coverage" if valid and len(valid) == len(priced)
                      and sessions[0]["price_date"] <= start.isoformat() and valid[-1][0] == cutoff
                      else "partial" if valid else "no_data")
            src = p.source(source_sha, "team_valuation_window", window_start=start.isoformat(), years=years,
                           valid_sessions=len(valid), price_sessions=len(priced), coverage_status=status,
                           first_valid_session=valid[0][0] if valid else None,
                           last_valid_session=valid[-1][0] if valid else None)
            values = [v for _, v in valid]
            for stat, func in (("min", min), ("median", statistics.median), ("max", max)):
                p.add("valuation-windows", symbol, f"{code}_{years}y_{stat}", cutoff, "security",
                      "historical_observed_sessions_v1", func(values) if values else None, "x", src,
                      reason=None if values else "no_valid_sessions")


def _market(p, m, objects, inputs, disclosures):
    out, hashes, cutoff = m["outputs"], m["input_sha256"], m["cutoff"]
    raw_prices = {(r["symbol"], r["date"]): r for r in csv_rows(inputs["prices"])}
    screens = {r["symbol"]: r for r in csv_rows(objects["screener"])}
    for row in csv_rows(inputs["splits"]):
        if row["ex_date"] > cutoff:
            continue
        src = p.source(hashes["splits"], "team_split_event", row["split_source"])
        if _number(row["factor"]) is None or float(row["factor"]) <= 0:
            raise ValueError("Invalid corporate action factor")
        p.add("actions", row["symbol"], "split_factor", row["ex_date"], "security", "ex_date_v1",
              row["factor"], "x", src)
    for name in sorted(k for k in objects if k.startswith("valuation/")):
        symbol = name.split("/")[1]
        sessions = list(csv_rows(objects[name]))
        if not sessions or sessions != sorted(sessions, key=lambda r: r["price_date"]):
            raise ValueError("Unordered or empty valuation history")
        last = sessions[-1]["price_date"]
        screen = screens[symbol]
        if last != screen["price_date"] or cutoff != screen["cutoff_date"]:
            raise ValueError("Screen and history disagree on session")
        year = str(int(float(screen["financial_fiscal_year"])))
        published = disclosures.get((symbol, year), {}).get("publication_date")
        p.db.execute("INSERT INTO research_screen_periods VALUES(?,?,?)",
                     (symbol, year if published and published < cutoff else None, last))
        for row in sessions:
            day = row["price_date"]
            if row["symbol"] != symbol or day > cutoff or not date.fromisoformat(day):
                raise ValueError("Unexpected market session")
            raw = raw_prices.pop((symbol, day))
            o, h, l, c, v = (_number(raw[f]) for f in ("open", "high", "low", "close", "volume"))
            valid = (raw["ohlc_valid"].lower() == "true" and None not in (o, h, l, c, v) and
                     l > 0 and h >= max(o, c, l) and l <= min(o, c) and v >= 0)
            if valid != (row["ohlc_valid"].lower() == "true"):
                raise ValueError("OHLC validation differs from handoff")
            feed = p.source(hashes["prices"], "team_market_csv", provider=raw["source_price"],
                            basis="source_quote_basis", source_price_unit="thousand_VND")
            for code, value in (("open", o), ("high", h), ("low", l), ("source_close", c), ("volume", v)):
                p.add("prices", symbol, code, day, "security", "handoff_ohlc_v1",
                      value * (1 if code == "volume" else 1000) if valid else None,
                      "shares" if code == "volume" else "VND/share", feed, reason=None if valid else "invalid_session")
            close_source = p.source(out[name], "team_verified_trade_close", row["trade_price_source"],
                                    input_sha256=hashes["trades"], price_basis=row["price_basis"])
            close_reason = None if row["close_vnd"] else ("invalid_session" if not valid else "raw_trade_close_unverified")
            p.add("prices", symbol, "close", day, "security", "unadjusted_trade_close", row["close_vnd"],
                  "VND/share", close_source, reason=close_reason)
            if day == last:
                p.add("quotes", symbol, "close", day, "security", "unadjusted_trade_close", row["close_vnd"],
                      "VND/share", close_source, reason=close_reason)
            share_source = p.source(out[name], "team_share_basis", row["share_basis_source"],
                                    input_sha256=hashes["shares"], method=row["share_basis_method"])
            for code, source, column in (("registered_shares", feed, "registered_shares"),
                                         ("outstanding_shares", share_source, "outstanding_shares")):
                val = _number(row[column])
                p.add("shares", symbol, code, day, "security", "team_share_basis_v1", val,
                      "shares", source, reason=None if val is not None else "share_basis_unverified")
            fiscal_period = str(int(float(row["fiscal_year"]))) if row["fiscal_year"] else None
            event = disclosures.get((symbol, fiscal_period), {})
            if row["publication_date"] and (row["publication_date"] >= day or event.get("publication_date") != row["publication_date"]):
                raise ValueError("Valuation uses a future or unverified annual disclosure")
            val_source = p.source(out[name], "team_point_in_time_valuation", row["report_url"],
                                  fiscal_period=fiscal_period, disclosure_date=row["publication_date"],
                                  valuation_period_status=row["valuation_period_status"],
                                  disclosure_sha256=hashes["disclosures"], trades_sha256=hashes["trades"],
                                  shares_sha256=hashes["shares"], splits_sha256=hashes["splits"])
            for code, column, missing in (("pb", "pb", "pb_missing_reason"), ("pe", "pe", "pe_missing_reason"),
                                          ("eps", "eps_annual_vnd", "pe_missing_reason"), ("bvps", "bvps_vnd", "pb_missing_reason")):
                val = _number(row[column])
                if val is not None and (not event or row["valuation_period_status"] != "verified"):
                    raise ValueError("Valuation lacks eligible financial inputs")
                if code in ("pb", "pe") and val is not None:
                    basis = _number(row["bvps_vnd" if code == "pb" else "eps_annual_vnd"])
                    if (not valid or not row["close_vnd"] or not basis or basis <= 0 or
                            not math.isclose(val, float(row["close_vnd"])/basis, rel_tol=1e-9)):
                        raise ValueError("Valuation differs from the session close and financial basis")
                p.add("valuations", symbol, code, day, "security", "verified_fy_basis_v3", val,
                      "x" if code in ("pb", "pe") else "VND/share", val_source,
                      reason=(row[missing] or "missing_financial_basis") if val is None else None)
            cap = row["market_cap_vnd"] if row["market_cap_method"] == "trade_close_x_verified_outstanding" else ""
            proxy = row["market_cap_registered_proxy_vnd"]
            cap_source = p.source(out[name], "team_market_cap", row["share_basis_source"],
                                  trades_sha256=hashes["trades"], shares_sha256=hashes["shares"], prices_sha256=hashes["prices"])
            for code, value, method in (("market_cap", cap, "close_x_verified_outstanding"),
                                        ("market_cap_registered_proxy", proxy, "close_x_registered_shares")):
                if code == "market_cap":
                    reason = close_reason or "share_basis_unverified"
                else:
                    reason = close_reason or ("pending_issuance_confirmation" if row["share_basis_method"] ==
                                              "exright_pending_issuance_confirmation" else "registered_basis_unverified")
                p.add("prices", symbol, code, day, "security", method, value, "VND", cap_source,
                      reason=reason if not value else None)
        if "valuation-windows" in p.allowed:
            _windows(p, symbol, cutoff, sessions, out[name])
    if any(r["close"] for r in raw_prices.values()):
        raise ValueError("Price observations missing from valuation partitions")


def _valuation_medians(p, m, objects):
    if not {"benchmarks", "valuations"} <= p.allowed:
        return
    cutoff = m["cutoff"]
    summaries = list(csv_rows(objects["valuation_group_medians"]))
    members = list(csv_rows(objects["valuation_group_members"]))
    universe = {r["symbol"] for r in csv_rows(objects["screener"])}
    if sorted(r["metric"] for r in summaries) != ["pb", "pe"] or len(members) != 2 * len(universe):
        raise ValueError("Incomplete valuation group definitions or member evidence")
    for summary in summaries:
        code = summary["metric"]
        rows = [r for r in members if r["metric"] == code]
        if (summary["cutoff_date"] != cutoff or len(rows) != len(universe) or {r["symbol"] for r in rows} != universe
                or any(r["cutoff_date"] != cutoff or r["eligible"] not in {"True", "False"} for r in rows)):
            raise ValueError("Valuation group period or universe differs from screen")
        eligible = {r["symbol"]: _number(r["multiple"]) for r in rows if r["eligible"] == "True"}
        facts = {r["symbol"]: (r["value"], r["record_sha"]) for r in p.db.execute(
            "SELECT symbol,value,record_sha FROM research_values WHERE resource='valuations' "
            "AND period=? AND code=? AND value>0", (cutoff, code))}
        listed = {s for s in summary["eligible_symbols"].split(",") if s}
        if (len(eligible) != int(summary["eligible_count"]) or eligible.keys() != listed or facts.keys() != listed
                or any(not math.isclose(facts[k][0], v, rel_tol=1e-9) for k, v in eligible.items())
                or any(not r["exclusion_reason"] for r in rows if r["eligible"] == "False")):
            raise ValueError("Valuation group eligibility differs from positive same-session multiples")
        median = _number(summary["group_median"])
        if not eligible:
            if median is not None:
                raise ValueError("A peer median requires eligible members")
            continue
        if median is None or not math.isclose(median, statistics.median(eligible.values()), rel_tol=1e-9):
            raise ValueError("Peer median differs from verified members")
        refs = {k: v[1] for k, v in facts.items()}
        p.db.execute("INSERT INTO research_benchmarks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            code.upper(), cutoff, "security", "median", "session", "team_positive_same_session_v3", "x", median,
            len(eligible), compact(sorted(eligible)), None, m["outputs"]["valuation_group_medians"],
            "authenticated_team_local_only", compact(refs)))


def _small_rows(db):
    result = {}
    for table, key_count in (("research_benchmarks", 6), ("research_reports", 2)):
        for row in db.execute("SELECT * FROM " + table):
            values = tuple(row)
            result[(table, *values[:key_count])] = values
    return result


def _inputs(data, manifest):
    handoff = _controlled(data, "raw/team_handoff")
    archive = json.loads((handoff / "state.json").read_bytes())["commit"]
    if not re.fullmatch("[0-9a-f]{40}", archive):
        raise ValueError("Invalid team archive version")
    decoded = {}
    for name, relative in FILES.items():
        body = checked(_controlled(data, Path("raw/team_handoff") / archive / relative), manifest["input_sha256"][name])
        if name in {"prices", "splits", "opening", "disclosures"}:
            decoded[name] = body
    return decoded


def _counts(db):
    return {t: db.execute("SELECT count(*) FROM " + t).fetchone()[0] for t in
            ("research_facts", "research_quality", "research_benchmarks", "research_reports", "research_screener")}


def sync(data, db_path):
    """Atomically install or withdraw the approved projection in its dedicated local database."""
    data = Path(data).resolve()
    path = _controlled(data, Path("raw/platform") / DB_NAME)
    if Path(db_path).resolve() != path:
        raise ValueError("Private database must use its dedicated local raw/platform path")
    from .private_store import secure_directory
    secure_directory(path.parent)
    with connection(path) as db:
        # Avoid mutating an existing platform or user database accidentally placed at this path.
        existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if existing and not existing <= {*TABLES, "research_runs"}:
            raise ValueError("Unexpected tables in private research database")
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT release_id,authorization FROM research_runs ORDER BY seq DESC LIMIT 1").fetchone()
        try:
            auth, manifest, allowed = _approval(data)
        except (OSError, ValueError, KeyError, TypeError):
            auth, manifest, allowed = "withdrawn", {}, set()
        if previous and previous["authorization"] == auth:
            return {"status": "NO_CHANGE" if allowed else "WITHHELD", "release_id": previous["release_id"],
                    "changed_rows": 0, "counts": _counts(db)}
        directory = _controlled(data, "raw/pipeline/financial/objects")
        if allowed:
            # The immutable manifest and every object referenced by it must match the approved snapshot.
            pin = digest(compact(manifest).encode())
            checked(directory / pin, pin)
            objects = {name: checked(directory / sha, sha) for name, sha in manifest["outputs"].items()}
            inputs = _inputs(data, manifest)
        prior_small = _small_rows(db)
        old_count = db.execute("SELECT count(*) FROM research_values").fetchone()[0]
        if old_count:
            db.execute("CREATE TEMP TABLE prior_values AS SELECT resource,symbol,code,period,scope,definition_version,"
                       "record_sha FROM research_values")
        for t in TABLES:
            db.execute("DELETE FROM " + t)
        if allowed:
            projection = Projection(db, allowed)
            disclosures = _financials(projection, manifest, objects, inputs)
            _market(projection, manifest, objects, inputs, disclosures)
            projection.flush()
            _valuation_medians(projection, manifest, objects)
            if _approval(data)[0] != auth:
                raise ValueError("Internal display receipt changed during projection")
        counts = _counts(db)
        new_count = counts["research_facts"] + counts["research_quality"]
        matched, equal = 0, 0
        if old_count and new_count:
            matched, equal = db.execute(
                "SELECT count(next.record_sha),coalesce(sum(next.record_sha=prev.record_sha),0) FROM prior_values prev "
                "LEFT JOIN research_values next USING(resource,symbol,code,period,scope,definition_version)").fetchone()
        small = _small_rows(db)
        changed = old_count + new_count - matched - equal
        changed += sum(prior_small.get(k) != small.get(k) for k in prior_small.keys() | small.keys())
        resources = sorted(DATASETS | {"reports", "quotes", "screener", "compare", "financial-quality"})
        release_id = digest((f"research-v{VERSION}:" + auth).encode())
        db.execute("INSERT INTO research_runs(release_id,created_at,changed_resources,changed_rows,authorization) VALUES(?,?,?,?,?)",
                   (release_id, datetime.now(timezone.utc).isoformat(), compact(resources), changed, auth))
        db.commit()
        return {"status": "UPDATED" if allowed else "WITHHELD", "release_id": release_id,
                "changed_rows": changed, "counts": counts}

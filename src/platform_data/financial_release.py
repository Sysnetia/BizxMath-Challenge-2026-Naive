"""Publish only a release explicitly approved for the public API by SHA-256.

The operator pins BIZMATH_FINANCE_RELEASE_SHA256 to an immutable JSON manifest in
data/approved/financial/<sha>.json. Clearing the approval and syncing withdraws the
active financial projection. Raw inboxes and private workbook outputs are never read.
"""
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from src.preprocessing.bank_benchmarks import BANKS, DENOMINATORS, aggregate_benchmarks

HASH = re.compile(r"[0-9a-f]{64}")
CODE = re.compile(r"[A-Za-z][A-Za-z0-9_.:/-]{0,119}")
KEY = ("resource", "symbol", "code", "period", "scope", "definition_version")
BENCH_KEY = ("code", "period", "scope", "method", "basis", "definition_version")
KINDS = {"financials", "prices", "quotes", "ratios", "actions", "shares", "valuations", "valuation-windows"}
DERIVED = {"ratios", "valuations", "valuation-windows"}
MARKET = {"prices", "quotes", "actions", "shares", "valuations", "valuation-windows"}


def _json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _hash(payload):
    return hashlib.sha256(payload).hexdigest()


def _url(value):
    if not isinstance(value, str):
        raise ValueError("Missing source URL")
    u = urlsplit(value)
    if u.scheme != "https" or not u.hostname or "." not in u.hostname or u.username or u.password or u.fragment:
        raise ValueError("Invalid public source reference")
    if any(k.lower() in {"access_token", "refresh_token", "token", "key", "sig", "signature", "code", "password"}
           for k in (x.partition("=")[0] for x in u.query.split("&"))):
        raise ValueError("Private credentials in public source reference")
    return value


def _time(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("Publication and availability timestamps require an explicit offset")
    return instant.astimezone(timezone.utc)


def _utc(instant):
    return instant.isoformat(timespec="microseconds")


@dataclass
class FinancialRelease:
    fingerprint: str
    status: str
    reason: str = ""
    facts: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    benchmarks: list = field(default_factory=list)

    def apply(self, put):
        put("financial_facts", KEY, self.facts)
        put("financial_quality", KEY, self.findings)
        put("benchmarks", BENCH_KEY, self.benchmarks)


def _receipt(digest, obj, now):
    if not HASH.fullmatch(digest) or obj["lineage"] not in {"independent_issuer", "official_exchange", "official_depository", "licensed_market_feed"}:
        raise ValueError("Unverified source lineage")
    if obj.get("status") != "approved" or obj.get("public_platform_display") is not True or obj.get("public_api_distribution") is not True:
        raise ValueError("Public distribution rights not cleared")
    if _time(obj["verified_at"]) > now or obj.get("valid_until") and _time(obj["valid_until"]) <= now:
        raise ValueError("Rights receipt not effective")
    urls = [_url(obj["source_url"]), _url(obj["rights_url"])]
    if any("tinixai" in url.casefold() or "ocr_annual_financials" in url.casefold() for url in urls):
        raise ValueError("Retired upstream source")
    version = obj["version"]
    if not isinstance(version,str) or not version.strip():
        raise ValueError("Missing upstream edition")
    return {"sha256":digest,"source_url":urls[0],"rights_url":urls[1],"version":version,
            "lineage":obj["lineage"],"available_at":_utc(_time(obj["available_at"])),
            "derivatives":obj.get("commercial_derivatives_cleared") is True}


def _period(value):
    if re.fullmatch(r"\d{4}", value):
        return date(int(value),12,31)
    if re.fullmatch(r"\d{4}-Q[1-4]",value):
        q = int(value[-1])
        return date(int(value[:4]),3*q,(31,30,30,31)[q-1])
    return date.fromisoformat(value)


def _decode(payload, snapshot, now):
    doc=json.loads(payload)
    if doc["schema_version"] != 1 or doc["status"] != "validated" or doc["layer"] != "public":
        raise ValueError("Invalid release declaration")
    receipts={k:_receipt(k,v,now) for k,v in doc["sources"].items()}
    expiries = [_time(r["valid_until"]) for r in doc["sources"].values() if r.get("valid_until")]
    projection = snapshot + ("|" + _utc(min(expiries)) if expiries else "")
    result=FinancialRelease(projection,"APPROVED")
    contracts=[]
    dates={}
    rights={}
    seen=set()
    for row in doc["observations"]:
        key={k:row[k] for k in KEY}
        identity=tuple(key.values())
        if identity in seen:
            raise ValueError("Duplicate financial observation")
        seen.add(identity)
        resource, symbol, code, period, scope, definition=identity
        if (resource not in KINDS or symbol not in BANKS or not CODE.fullmatch(code)
                or not CODE.fullmatch(definition) or row["validation_status"] != "validated"):
            raise ValueError("Unvalidated financial observation key")
        scopes={"standalone","consolidated"}
        if resource in MARKET:
            scopes.add("security")
        if scope not in scopes:
            raise ValueError("Unknown reporting scope")
        end_period=_period(period)
        refs=[receipts[h] for h in sorted(set(row["input_sha256"]))]
        if not refs:
            raise ValueError("Missing point-in-time source references")
        if resource in {"financials","ratios"} and any(r["lineage"]!="independent_issuer" for r in refs):
            raise ValueError("Statement requires independent issuer lineage")
        if resource in DERIVED and any(not r["derivatives"] for r in refs):
            raise ValueError("Derived-data rights not cleared")
        unit=row["unit"]
        if not isinstance(unit,str) or not unit.strip() or len(unit)>100:
            raise ValueError("Missing or invalid financial unit")
        input_time=max(_time(r["available_at"]) for r in refs)
        publication=_time(row["published_at"])
        if input_time>publication or publication>now:
            raise ValueError("Input published after result or result still embargoed")
        if resource in {"ratios", "financials"} and end_period>publication.date():
            raise ValueError("Reported financial period has not closed")
        if resource in {"valuations","valuation-windows","prices","quotes"}:
            as_of=datetime.fromisoformat(row["as_of"])
            if as_of.tzinfo is None or input_time>as_of or as_of>publication or as_of.date()!=end_period:
                raise ValueError("Market session uses unavailable information")
        ref_text=_json(refs)
        source_sha=refs[0]["sha256"] if len(refs)==1 else _hash(ref_text.encode())
        record={**key,"source_sha256":source_sha,"published_at":_utc(publication),"sources_json":ref_text}
        if row["value"] is None:
            if row.get("missing_reason") not in {"not_disclosed","insufficient_history","missing_input","invalid_denominator",
                                                "definition_change","pending_review","no_trade","unavailable_as_of"}:
                raise ValueError("Missing financial value requires a reason")
            result.findings.append({**record,"missing_reason":row["missing_reason"]})
            continue
        value=row["value"]
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
            raise ValueError("Invalid financial value")
        evidence=_json(sorted({r["rights_url"] for r in refs}))
        record.update(value=float(value),unit=unit,source_url=refs[0]["source_url"],rights_evidence=evidence,
                      input_available_at=_utc(input_time))
        record["record_sha"]=_hash(_json(record).encode())
        result.facts.append(record)
        if resource=="ratios" and code.upper() in DENOMINATORS:
            if unit!="%":
                raise ValueError("Bank benchmark requires percent")
            contracts.append({"bank":symbol,"indicator_code":code.upper(),"basis":row["basis"],"period":period,
                              "statement_scope":scope,"definition_id":definition,"value_pct":value,
                              "usage_status":"commercial_derivatives_cleared","input_ref":record["record_sha"],
                              "denominator_type":row.get("denominator_type"),"denominator_vnd_bn":row.get("denominator_vnd_bn")})
            dates[record["record_sha"]]=record["published_at"]
            rights[record["record_sha"]]=set(json.loads(evidence))
    for r in aggregate_benchmarks(contracts):
        inputs=r["input_refs"]
        hashes=list(inputs.values())
        result.benchmarks.append(dict(code=r["indicator_code"],period=r["period"],scope=r["statement_scope"],method=r["method"],
                                      basis=r["basis"],definition_version=r["definition_id"],unit=r["unit"],value=r["value"],
                                      sample_size=r["n_valid"],members_json=_json(r["sample_banks"]),inputs_json=_json(inputs),
                                      published_at=max(dates[h] for h in hashes),source_sha256=_hash(_json(inputs).encode()),
                                      rights_evidence=_json(sorted(set().union(*(rights[h] for h in hashes))))))
    return result


def approved_release(data_dir, *, now=None):
    """Resolve an immutable operator pin each sync, including license expiry and removal."""
    pin=os.environ.get("BIZMATH_FINANCE_RELEASE_SHA256","")
    if not pin:
        return FinancialRelease("disabled","NOT_APPROVED","No approved financial publication")
    try:
        if not HASH.fullmatch(pin):
            raise ValueError("Invalid release approval")
        path=Path(data_dir).resolve()/"approved"/"financial"/(pin+".json")
        if path.resolve()!=path:
            raise ValueError("Financial release path must be contained in its approved directory")
        payload=path.read_bytes()
        if _hash(payload)!=pin:
            raise ValueError("Release differs from the approved checksum")
        return _decode(payload,pin,now or datetime.now(timezone.utc))
    except (OSError,TypeError,KeyError,ValueError,OverflowError):
        return FinancialRelease("held:"+_hash(pin.encode()),"REVIEW_REQUIRED","Approval, checksum, lineage, rights or point-in-time checks failed")


def can_read(db, *, now=None):
    """Read-time guard while a previously published release awaits scheduled withdrawal."""
    pin=os.environ.get("BIZMATH_FINANCE_RELEASE_SHA256","")
    if not HASH.fullmatch(pin):
        return False
    row=db.execute("SELECT inputs_json FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
    if not row:
        return False
    authorization=json.loads(row[0]).get("finance_publication","")
    approved, _, end=authorization.partition("|")
    return approved==pin and (not end or _time(end)>(now or datetime.now(timezone.utc)))

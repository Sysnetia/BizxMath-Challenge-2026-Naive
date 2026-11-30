"""Extract explicitly dated system credit growth from licensed Taking Stock editions."""

import calendar
import hashlib
import io
import json
import re
from collections import defaultdict
from decimal import Decimal

import pypdf

from .macro_http import atomic_write
from . import nso_yearbook


PARSER_VERSION = "taking-stock-credit-v2"
MONITORING_SCREEN = "monitoring-credit-rights-v1"
CONVERTER = f"pypdf-{pypdf.__version__}-native-pages-v1"
FIELDS = (
    "code", "period", "value", "unit", "frequency", "scope", "source_status",
    "document_id", "document_version", "page", "source_locator", "extraction_method",
    "sha256", "source_url", "publication_date", "rights_url", "retrieved_at",
    "parser_version", "evidence", "validation_status",
)
# Match only explicit English narrative grammar. No table-, edition-, page- or
# value-specific rules. Other layouts, languages and measures stay in review.
SUBJECT = re.compile(r"\b(?:credit growth|credit (?:expanded|grew))\b", re.I)
MONTHS = {name.lower(): n for n, name in enumerate(calendar.month_name) if n}
DATE = r"(?P<month>" + "|".join(MONTHS) + r") (?P<year>20\d{2})\b"
NUMBER = r"(?P<value>[−+-]?\d+(?:\.\d+)?)\s*(?:percent\b|%)"
MEASURE = re.compile(
    r"(?P<qualifier>(?:(?:about|around|approximately) )?)" + NUMBER
    + r"\s*\(\s*(?P<basis>year[- ]on[- ]year|year[- ]to[- ]date|y/y|yoy|ytd)\s*\)"
    + r"\s+(?:as of|in|at (?:the )?end of|by (?:the )?end of) " + DATE, re.I)
BRIDGE = re.compile(
    r"(?: (?:is estimated to have|which|has|had|was|is|remained|has been|been|"
    r"accelerated|decelerated|moderated|slowed|picked up|markedly|elevated|strong|"
    r"robust|reached|stood|came|at|by|to|coming in at|fell|rose|increased|decreased)"
    r"|,)*\s*", re.I)
PERCENT = re.compile(NUMBER, re.I)
FORWARD = re.compile(r"\b(?:target\w*|project\w*|forecast\w*|expect\w*|aim\w*|"
                     r"anticipat\w*|predict\w*|could|would|will|if|assum\w*)\b", re.I)
RESTRICTED = re.compile(r"\b(?:consumer|private[- ]sector|household|corporate|retail|"
                        r"industrial|manufacturing|construction|agricultur\w*|real estate|"
                        r"China|Chinese|Thailand|Indonesia|Malaysia|Philippin\w*|global|regional)\b", re.I)


def convert(data_dir, row, *, write_cache=True):
    """Immutable PDF -> page-numbered native text, caching only a verified conversion."""
    sha = row["sha256"]
    if not re.fullmatch(r"[a-f0-9]{64}", sha):
        raise ValueError("Invalid PDF digest")
    root = data_dir / "raw/reports"
    raw = (root / "objects" / (sha + ".pdf")).read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("Original PDF digest mismatch")
    directory = root / "converted" / sha
    yearbook = nso_yearbook.cleared_document(row)
    converter = CONVERTER + "-yearbook-banking-v1" if yearbook else CONVERTER
    output = directory / (converter + ".json")
    # A catalog digest authenticates the cached conversion across updates. A fresh
    # catalog or a bad/missing cache regenerates directly from the verified PDF.
    if output.exists() and row.get("converted_sha256"):
        encoded = output.read_bytes()
        if hashlib.sha256(encoded).hexdigest() == row["converted_sha256"]:
            result = json.loads(encoded)
            if result.get("converter") == converter and result.get("sha256") == sha:
                return result["pages"], output, row["converted_sha256"]
    reader = pypdf.PdfReader(io.BytesIO(raw))
    indices = nso_yearbook.page_indices(reader) if yearbook else range(len(reader.pages))
    pages = [{"page": n + 1, "text": reader.pages[n].extract_text() or ""} for n in indices]
    encoded = (json.dumps(dict(converter=converter, sha256=sha, pages=pages),
                          ensure_ascii=False) + "\n").encode()
    if write_cache:
        atomic_write(output, encoded)
    return pages, output, hashlib.sha256(encoded).hexdigest()


def page_candidates(text, page, row):
    if row.get("report_type") == "statistical_yearbook":
        if nso_yearbook.cleared_document(row):
            yield from nso_yearbook.candidates(text, page, row)
        return
    text = " ".join(text.replace("\u00ad", "").split())
    if row.get("report_type") == "macro_monitoring":
        # These originals license the Bank's work. Locate the separate data credit
        # without extracting the underlying SBV observations or chart values.
        source = re.search(r"financial sector data.{0,100}?State Bank of Viet\s*nam", text, re.I)
        if source:
            item = dict.fromkeys(FIELDS, "")
            item.update(document_id=row["document_id"], document_version=row["version"],
                        sha256=row["sha256"], source_url=row["source_url"], rights_url=row["rights_url"],
                        retrieved_at=row["retrieved_at"], publication_date=row["publication_date"],
                        parser_version=MONITORING_SCREEN, page=page, extraction_method="native_pdf_text",
                        source_locator=f"PDF page {page}, data-source note", evidence=source.group(),
                        reason="third_party_financial_data_rights_unverified", validation_status="held")
            yield item
        return
    if row.get("report_type", "country_economic_update") != "country_economic_update":
        return
    # Split English sentences without splitting decimals. Do not cross pages
    # or sentences to recover a missing basis/year from a neighbouring fact.
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        for subject in SUBJECT.finditer(sentence):
            start = subject.end()
            following = sentence[start:start + 160]
            percent = PERCENT.search(following)
            if not percent:
                continue
            match = MEASURE.search(following)
            before = sentence[:subject.start()]
            reason = ""
            period = code = ""
            value = percent["value"]
            status = "reported"
            if not match:
                reason = "missing_or_unsupported_basis_unit_or_date"
            else:
                value = match["value"]
                period = f"{match['year']}-{MONTHS[match['month'].lower()]:02d}"
                tail = re.split(r"[,;:.]", following[match.end():], maxsplit=1)[0]
                basis = "ytd" if re.fullmatch(r"year[- ]to[- ]date|ytd", match["basis"], re.I) else "yoy"
                code = f"wb_report_credit_growth_{basis}_m"
                if Decimal(value.replace("−", "-")) < -100:
                    reason = "invalid_growth_of_credit_stock"
                elif not BRIDGE.fullmatch(following[:match.start()]):
                    reason = "ambiguous_subject_or_measure"
                elif FORWARD.search(before + following[:match.start()] + " " + tail):
                    reason = "target_or_projection"
                elif RESTRICTED.search(before + " " + tail) or period > row["publication_date"][:7] or period < "2015-01":
                    reason = "scope_or_period_unverified"
                status = "estimated" if "estimat" in following[:match.start()].lower() else "reported"
                if match["qualifier"]:
                    status += "_approximate"
            end = start + (match.end() if match else min(len(following), percent.end() + 60))
            if match and reason:
                end += len(tail)
            yield dict(
                code=code, period=period, value=value.replace("−", "-"), unit="%", frequency="M",
                scope="banking_system", source_status=status, page=page, reason=reason,
                source_locator=f"PDF page {page}, national credit narrative",
                document_id=row["document_id"], document_version=row["version"], sha256=row["sha256"],
                source_url=row["source_url"], rights_url=row["rights_url"],
                publication_date=row["publication_date"], retrieved_at=row.get("retrieved_at", ""),
                evidence=sentence[max(0, subject.start()-55):end], extraction_method="native_pdf_text",
                parser_version=PARSER_VERSION, validation_status="candidate",
            )


def resolve(candidates):
    groups = defaultdict(list)
    review = []
    for item in candidates:
        if item["reason"]:
            review.append(item)
        else:
            groups[item["code"], item["period"]].append(item)
    facts = []
    for key in sorted(groups):
        records = groups[key]
        if all(r["document_id"].startswith("nso-yearbook-") for r in records):
            # New annual editions revise preliminary and earlier year-end stocks.
            vintage = max(r["publication_date"] for r in records)
            records = [r for r in records if r["publication_date"] == vintage]
        if len({Decimal(x["value"]) for x in records}) > 1:
            review.extend(dict(x, reason="conflicting_reported_values") for x in records)
            continue
        # Cite the earliest edition and printed occurrence for repeated, agreeing facts.
        first = min(records, key=lambda x: (x["publication_date"], x["document_id"], x["page"]))
        facts.append({**{name: first[name] for name in FIELDS}, "validation_status": "validated"})
    return facts, review

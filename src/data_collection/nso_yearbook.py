"""National monetary tables from the official open Statistical Yearbook of Viet Nam."""

import hashlib
import html
import io
import json
import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import urlencode

from pypdf import PdfReader


BASE = "https://www.nso.gov.vn"
DECISION = BASE + "/wp-content/uploads/2025/08/QD1043-danh-muc-du-lieu-mo-nso-2025.pdf"
LAW = "https://mst.gov.vn/van-ban-phap-luat/24987.htm"
LICENSE = "commercial_nso_open_data"
VERSION = "nso-yearbook-banking-v2"
DEFINITION = {
    "m2_eoy": ("m2", "Total means of payment at 31 December, using the Vietnamese Yearbook definition."),
    "funding_stock_eoy": ("funding", "Funds mobilized by credit institutions and foreign bank branches at 31 December, including issued valuable papers."),
    "funding_growth_yoy": ("funding", "Published growth of funds mobilized since the preceding 31 December, including issued valuable papers."),
    "credit_stock_eoy": ("loans", "Credit outstanding of credit institutions and foreign bank branches at 31 December."),
    "credit_growth_yoy": ("credit_yoy", "Published year-on-year growth of credit outstanding at 31 December."),
    "household_savings_eoy": ("household", "Household savings deposits at 31 December, sum of VND and foreign-currency components in trillion VND."),
    "organization_deposits_eoy": ("organization", "Deposits of economic organizations at 31 December, sum of VND and foreign-currency components in trillion VND."),
    "m2_revised_eoy": ("m2", "Total liquidity under the NHNN methodology revised from December 2025. Billion VND at year end."),
    "deposits_revised_eoy": ("deposits", "Total deposits under the institutional classification effective December 2025. Excludes currency and issued valuable papers. Billion VND at year end."),
    "loan_rate_low": ("lending", "Lower bound of the reported average VND lending rate range at commercial banks, new and existing loans, annual edition."),
    "loan_rate_high": ("lending", "Upper bound of the reported average VND lending rate range at commercial banks, new and existing loans, annual edition."),
    "priority_loan_rate": ("lending", "Reported approximate average short-term VND lending rate for priority sectors, annual edition."),
}
SERIES = {"nso_yb_" + name + "_a": dict(frequency="A",
          unit="%" if "growth" in name or "rate" in name else "billion VND" if "revised" in name else "trillion VND",
          definition=definition, target=target) for name, (target, definition) in DEFINITION.items()}

def required_codes(year):
    # December 2025 changed the statistical methodology and the deposit sectors.
    liquidity = {"m2_revised_eoy", "deposits_revised_eoy"} if int(year) >= 2025 else {
        "m2_eoy", "funding_stock_eoy", "funding_growth_yoy", "household_savings_eoy", "organization_deposits_eoy"}
    return {"nso_yb_" + name + "_a" for name in liquidity | {"credit_stock_eoy", "credit_growth_yoy"}}


class PDFLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            link = dict(attrs).get("href", "")
            if re.fullmatch(re.escape(BASE) + r"/wp-content/uploads/20\d{2}/\d{2}/[^?#/]+\.pdf", link, re.I):
                self.links.add(link)


def cleared_document(row):
    year = row.get("reference_period", "")
    public = row.get("publisher_document_date", "")
    return bool(re.fullmatch(r"20\d{2}", year) and int(year) >= 2024
        and row.get("document_id") == "nso-yearbook-" + year
        and row.get("report_type") == "statistical_yearbook" and row.get("publisher") == "NSO"
        and row.get("title", "").casefold() == "niên giám thống kê " + year
        and row.get("rights_status") == LICENSE and row.get("rights_url") == DECISION
        and LAW in row.get("rights_evidence", "") and row.get("attribution")
        and re.fullmatch(r"20\d{2}-\d\d-\d\d", public) and public >= "2025-09-01"
        and re.fullmatch(re.escape(BASE) + r"/[a-z0-9-]+/20\d\d/\d\d/nien-giam-thong-ke-" + year + r"(?:-\d+)?/", row.get("source_url", ""))
        and re.fullmatch(re.escape(BASE) + r"/wp-content/uploads/(?:2025/(?:09|1[012])|20(?:2[6-9]|[3-9]\d)/\d{2})/[^/?#]*" + year + r"[^/?#]*\.pdf", row.get("download_url", ""), re.I))


def discover(meta, config):
    from .report_archive import metadata_row
    posts = []
    for page in range(1, 11):
        params = {"search": "Niên giám thống kê", "search_columns[]": "post_title",
                  "after": "2025-09-01T00:00:00", "per_page": 50, "page": page,
                  "_fields": "date_gmt,link,slug,title"}
        batch = json.loads(meta.get(config["api"] + "?" + urlencode(params), max_bytes=2_000_000))
        if not isinstance(batch, list):
            raise ValueError("Unrecognized NSO publication index")
        posts.extend(batch)
        if len(batch) < 50:
            break
    else:
        raise ValueError("Incomplete NSO publication index")
    latest = {}
    for post in posts:
        title = html.unescape(post["title"]["rendered"]).strip()
        m = re.fullmatch(r"Niên giám thống kê (20\d{2})", title, re.I)
        if m and int(m[1]) >= 2024 and re.fullmatch(
                re.escape(BASE) + r"/[a-z0-9-]+/20\d{2}/\d{2}/nien-giam-thong-ke-" + m[1] + r"(?:-\d+)?/", post["link"]):
            if m[1] not in latest or latest[m[1]]["date_gmt"] < post["date_gmt"]:
                latest[m[1]] = post
    if not latest:
        raise ValueError("No national Yearbooks in NSO publication index")
    for year, post in sorted(latest.items()):
        landing = meta.get(post["link"], max_bytes=2_000_000).decode("utf8")
        links = PDFLinks()
        links.feed(landing)
        matching = [link for link in links.links if year in link.rsplit("/", 1)[-1]]
        if len(matching) != 1:
            raise ValueError(f"Ambiguous NSO original PDF for {year}")
        posted = datetime.fromisoformat(post["date_gmt"]).date().isoformat()
        yield metadata_row(document_id="nso-yearbook-" + year, title="Niên giám thống kê " + year,
              publisher="NSO", report_type="statistical_yearbook", topic="Macroeconomy and banking",
              reference_period=year, publication_date=posted, publisher_document_date=posted,
              source_url=post["link"], download_url=matching[0], rights_status=LICENSE,
              rights_url=DECISION, rights_evidence=config["evidence"], series="Niên giám thống kê",
              publication_frequency="annual", attribution=f"Cục Thống kê, Niên giám thống kê {year}, {post['link']}",
              reason="Official electronic Yearbook designated open by Decision 1043. Preserve attribution and notices.")


def collect(row, binaries):
    if not cleared_document(row):
        raise ValueError("NSO edition/source outside reviewed scope")
    def validate(payload):
        if not payload.startswith(b"%PDF-") or b"%%EOF" not in payload[-2048:]:
            raise ValueError("Truncated NSO PDF")
        reader = PdfReader(io.BytesIO(payload))
        if reader.is_encrypted or not reader.pages:
            raise ValueError("Inaccessible NSO Yearbook PDF")
        # Some editions start with an illustrated cover. The national-library
        # bibliographic entry is on the following title/copyright pages.
        title_pages = fold(" ".join(reader.pages[i].extract_text() or "" for i in range(min(4, len(reader.pages)))))
        if not re.search(r"nien giam thong ke viet nam nam\s+" + row["reference_period"] + r"\b", title_pages):
            raise ValueError("NSO bibliographic title/year does not match publication")
    payload = binaries.get(row["download_url"], suffix=".pdf", validate=validate, max_bytes=64*1024*1024)
    validate(payload)
    sha = hashlib.sha256(payload).hexdigest()
    row.update(sha256=sha, file_size=str(len(payload)), storage_reference="data/raw/reports/objects/" + sha + ".pdf",
               download_status="archived", extraction_status="not_started",
               retrieved_at=binaries.index[row["download_url"]]["retrieved_at"])


def fold(text):
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
                            if not unicodedata.combining(c)).split())


def page_indices(reader):
    """Read the overview and national accounts/banking chapters. Fall back to all pages when unbookmarked."""
    sections = [(fold(item.title), reader.get_destination_page_number(item)) for item in reader.outline if not isinstance(item, list)]
    selected = set()
    for i, (title, start) in enumerate(sections):
        if i == 0 or "tai khoan" in title or "national accounts" in title:
            stop = sections[i + 1][1] if i + 1 < len(sections) else len(reader.pages)
            selected.update(range(start, stop))
    if not any("tai khoan" in name or "national accounts" in name for name, _ in sections):
        return range(len(reader.pages))
    return sorted(selected)


def candidates(text, page, doc):
    """Read repeated annual columns from complete stock/growth tables, retaining the source rows."""
    normalized = fold(text)
    year = doc["reference_period"]
    def observation(name, period, value, excerpt, method, label, status="reported"):
        code = "nso_yb_" + name + "_a"
        return dict(code=code, period=period, value=str(value), unit=SERIES[code]["unit"], frequency="A",
                    scope="banking_system", source_status=status, document_id=doc["document_id"],
                    document_version=str(doc["version"]), page=page, source_locator=f"PDF page {page}; {label}; {period}; {name}",
                    extraction_method=method, sha256=doc["sha256"], source_url=doc["source_url"],
                    publication_date=doc["publication_date"], rights_url=doc["rights_url"], retrieved_at=doc["retrieved_at"],
                    parser_version=VERSION, evidence=excerpt, validation_status="candidate", reason="")
    # The overview can repeat the banking chapter. The resolver checks agreement.
    paragraph = " ".join(text.split()).replace("short -term", "short-term")
    if re.search(r"\b(?:in|December 31,) " + year + r"\b", paragraph, re.I):
        for clause in re.split(r"[;]|(?<=[a-z)%])\.\s+", paragraph):
            if re.search(r"\b20\d\d\b", clause) and year not in clause:
                continue
            bounds = re.search(r"\baverage (?:VND )?lending (?:interest )?rates?\b([^;]{10,155}?)"
                    r"(\d+(?:\.\d+)?)\s*%?\s*(?:-|–|to|and)\s*(\d+(?:\.\d+)?)\s*%\s*"
                    r"(?:per (?:year|annum)|p\.a\.)", clause, re.I)
            if bounds and all(word in bounds[0].lower() for word in ("vnd", "commercial banks", "new")) and re.search(
                    r"\b(old|existing|outstanding)\b", bounds[1], re.I) and not re.search(r"\b(ceiling|maximum|forecast|target)\b", bounds[1], re.I):
                if Decimal(bounds[2]) > Decimal(bounds[3]):
                    raise ValueError("SCHEMA_CHANGED: inverted lending rate range")
                for name, value in (("loan_rate_low", bounds[2]), ("loan_rate_high", bounds[3])):
                    yield observation(name, year, value, bounds[0], "native_pdf_text", "published VND loan rate range")
            rate = re.search(r"average short[- ]term lending (?:interest )?rate in VND for (?:priority|prioritized) "
                    r"(?:areas|sectors) (?:was|stood at) (?:about |around |approximately )?(\d+(?:\.\d+)?)"
                    r"\s*%\s*per (?:year|annum)", clause, re.I)
            if rate:
                yield observation("priority_loan_rate", year, rate[1], rate[0], "native_pdf_text",
                                  "priority sector short-term lending", "approximate")
    if ("total liquidity, deposits in " + year in normalized and "outstanding (bill.vnd)" in normalized
            and int(year) >= 2025):
        amounts = {}
        for key, label in (("m2_revised_eoy", "Total liquidity"), ("deposits_revised_eoy", "Deposits"),
                           ("cash", "Cash circulated outside the banking system"), ("papers", "Valuable papers issued")):
            matches = re.findall(r"(?im)\b" + label + r"[ \t]+(\d+)[ \t]+\d+[,\.]\d+\s*$", text)
            if len(matches) != 1:
                raise ValueError("SCHEMA_CHANGED: ambiguous revised liquidity row " + label)
            amounts[key] = int(matches[0])
        if abs(amounts["m2_revised_eoy"] - amounts["deposits_revised_eoy"] - amounts["cash"] - amounts["papers"]) > 2:
            raise ValueError("Revised monetary aggregate fails component reconciliation")
        for name, label in (("m2_revised_eoy", "Total liquidity"), ("deposits_revised_eoy", "Deposits")):
            yield observation(name, year, amounts[name], f"Outstanding (Bill.VND) | {label} {amounts[name]}",
                              "native_pdf_table", "revised total liquidity and deposits")
        return
    liquidity = "tong phuong tien thanh toan, so du huy dong von" in normalized
    credit = "du no tin dung cua cac to chuc tin dung" in normalized
    if not (liquidity or credit) or "31/12" not in text or "short-term" not in normalized and "cash circulated" not in normalized:
        return
    numbers = r"[−-]?\d+(?:[,.]\d+)?"
    year_head = re.search(r"\b(20\d\d(?:\s+20\d\d)+)\s+(?:so bo\s+prel\.?\s+)?(20\d\d)\b", normalized)
    if not year_head:
        return
    years = re.findall(r"20\d\d", year_head.group())
    if len(set(years)) != len(years) or sorted(years) != years or years[-1] != doc["reference_period"]:
        raise ValueError("SCHEMA_CHANGED: yearbook reference columns")
    value_tail = re.compile(r"((?:" + numbers + r"\s+){" + str(len(years)-1) + "}" + numbers + r")$")
    blocks = []
    carry = []
    for line in text.splitlines():
        line = " ".join(line.split()).strip()
        if not line:
            continue
        match = value_tail.search(line)
        if not match:
            carry.append(line)
            continue
        label = " ".join([*carry[-3:], line[:match.start()].strip()])
        vals = [Decimal(v.replace(",", ".").replace("−", "-")) for v in match[1].split()]
        blocks.append((fold(label), vals, line))
        carry = []
    def items(label, data=blocks):
        return [(vals, line) for title, vals, line in data if label in title]
    def single(label, data=blocks):
        found = items(label, data)
        if len(found) != 1:
            raise ValueError(f"SCHEMA_CHANGED: expected one national Yearbook row for {label}")
        return found[0]
    output = {}
    if liquidity:
        funding = single("of foreign bank as of annual 31st december")
        if "growth rate compared with" in normalized:
            output["funding_growth_yoy"] = funding
        else:
            total = single("outstanding (trill. dongs)")
            cash = single("cash circulated outside")
            if any(abs(a-b-c)>Decimal("0.2") for a,b,c in zip(total[0], cash[0], funding[0])):
                raise ValueError("Yearbook M2 does not reconcile to currency and funding")
            output.update(m2_eoy=total, funding_stock_eoy=funding)
            for key, label in (("household_savings_eoy","tien gui tiet kiem cua dan cu"),
                               ("organization_deposits_eoy","tien gui cua cac to chuc kinh te")):
                pairs = items(label)
                if len(pairs) != 2:
                    raise ValueError("SCHEMA_CHANGED: expected both currency sections for deposits")
                output[key] = ([a+b for a,b in zip(pairs[0][0], pairs[1][0])], pairs[0][1] + " + " + pairs[1][1])
            papers = single("valuable papers issued")
            for sums in zip(funding[0], output["household_savings_eoy"][0], output["organization_deposits_eoy"][0], papers[0]):
                if abs(sums[0] - sum(sums[1:])) > Decimal("0.3"):
                    raise ValueError("Yearbook funding does not reconcile across sectors and instruments")
    elif credit:
        if "growth rate (%)" not in normalized or not re.search(r"trill\. (?:dongs|vnd)\b", normalized):
            raise ValueError("SCHEMA_CHANGED: expected levels and annual growth with units")
        values = items("so du - outstanding")
        if len(values) != 2:
            raise ValueError("SCHEMA_CHANGED: credit level and growth rows")
        output.update(credit_stock_eoy=values[0], credit_growth_yoy=values[1])
    for name, (vals, excerpt) in output.items():
        for i, (period, value) in enumerate(zip(years, vals)):
            status = "preliminary" if i == len(years)-1 and "prel." in year_head.group() else "reported"
            yield observation(name, period, value, " ".join(years) + " | " + excerpt, "native_pdf_table",
                              "national year-end " + ("liquidity/funding table" if liquidity else "credit table"), status)

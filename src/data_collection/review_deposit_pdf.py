"""Read a lawfully supplied SBV monthly PDF and emit a banking-ledger candidate."""

import argparse
import hashlib
import io
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from pypdf import PdfReader


def review(text, period):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ValueError("Expected YYYY-MM")
    plain = unicodedata.normalize("NFKD", text.casefold()).replace("đ", "d")
    plain = " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())
    year, month = period.split("-")
    if (not re.search(rf"thang 0?{int(month)}\s*/\s*{year}\b", plain)
            or "ngan hang nha nuoc" not in plain or "lai suat tien gui bang vnd binh quan" not in plain
            or "nhtm trong nuoc" not in plain):
        raise ValueError("Expected the SBV domestic-bank VND deposit release for this month")
    # Keep each pair next to its stated tenor; the page also contains lending and USD rates.
    facts = {}
    for label, tenor in (("1m_lt6m", "1 thang den duoi 6 thang"), ("6m_12m", "6 thang den 12 thang")):
        number = r"(\d+(?:[.,]\d+)?)"
        pattern = (number + r"\s*[-–]\s*" + number + r"\s*%/nam doi voi tien gui co ky han tu " + tenor)
        matches = re.findall(pattern, plain)
        if len(matches) != 1:
            raise ValueError(f"Ambiguous or missing band: {label}")
        low, high = (v.replace(",", ".") for v in matches[0])
        if float(low) > float(high):
            raise ValueError(f"Reversed deposit band: {label}")
        facts.update({f"deposit_{label}_low": low, f"deposit_{label}_high": high})
    return facts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="Local original with permission to process")
    parser.add_argument("--period", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--rights-evidence", required=True, help="Terms URL or local permission reference")
    args = parser.parse_args()
    url = urlsplit(args.source_url)
    if url.scheme != "https" or url.hostname not in {"sbv.gov.vn", "www.sbv.gov.vn"}:
        parser.error("Expected an official SBV document URL")
    raw = args.file.read_bytes()
    facts = review(PdfReader(io.BytesIO(raw)).pages[0].extract_text(), args.period)
    print(json.dumps(dict(period=args.period, url=args.source_url, page=1, facts=facts,
                          sha256=hashlib.sha256(raw).hexdigest(), locator="1. Lai suat tien gui, VND",
                          extraction_method="native_pdf_text", rights_evidence=args.rights_evidence),
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

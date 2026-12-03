"""Verify the team's 27 existing issuer references. Fetch identifying facts only."""
import argparse
import csv
from datetime import datetime, timezone
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.request import urlopen
from urllib.parse import urljoin

from src.data_collection.macro_http import atomic_write

ROOT = Path(__file__).resolve().parents[2]
FIELDS = ("bank_id", "security_id", "symbol", "name_vi", "name_en", "short_name", "isin",
          "exchange", "first_trading_date", "website", "ir_url", "subindustry", "source_url",
          "verified_on", "verification_status", "issuer_url")


class Labels(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.links = {}
        self.href = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")

    def handle_endtag(self, tag):
        if tag == "a":
            self.href = None

    def handle_data(self, data):
        value = " ".join(data.split())
        if value:
            self.text.append(value)
            if self.href:
                self.links[value] = self.href

    def value(self, label):
        matches = [i for i, t in enumerate(self.text) if t.casefold() == label.casefold()]
        if len(matches) != 1:
            raise ValueError("Missing or ambiguous issuer profile label")
        return next(t for t in self.text[matches[0] + 1:] if t not in {"(*)", ":"})


def identify(payload, symbol):
    parser = Labels()
    parser.feed(payload.decode("utf-8-sig"))
    if parser.value("Mã chứng khoán:") != symbol:
        raise ValueError("Publisher security differs from team mapping")
    isin = parser.value("Mã ISIN:")
    if not re.fullmatch(r"VN[A-Z0-9]{9}[0-9]", isin):
        raise ValueError("Unexpected ISIN")
    digits = "".join(str(ord(c) - 55) if c.isalpha() else c for c in isin)
    check = sum(sum(divmod(int(c) * (2 if i % 2 else 1), 10)) for i,c in enumerate(reversed(digits)))
    if check % 10:
        raise ValueError("ISIN check digit mismatch")
    venue = parser.value("Nơi giao dịch").upper()
    if venue not in {"UPCOM", "HNX", "HOSE", "HSX"}:
        raise ValueError("Unexpected trading venue")
    name = parser.value("Tên Tổ chức đăng ký chứng khoán:")
    ref = parser.links.get(name, "")
    issuer = urljoin("https://vsdc.vn/", ref) if re.fullmatch(r"/(?:vi/)?id/\d+",ref) else None
    return dict(isin=isin, name_vi=name, issuer_url=issuer,
                exchange={"UPCOM": "UPCoM", "HSX": "HOSE"}.get(venue, venue))


def refresh(root=ROOT):
    symbols = json.loads((root / "data/metadata/banks.json").read_bytes())["banks"]
    source = (root / "market-data/collect_bank_stock_prices.py").read_text("utf8")
    urls = dict(re.findall(r'"([A-Z]{3})": "(https://vsdc.vn/vi/s-detail/\d+)"', source))
    if set(symbols) != set(urls):
        raise ValueError("The existing team's issuer map does not match the 27-bank universe")
    # Publisher profile fields belong to the private verification workspace.
    target = root / "data/raw/bank_identity/bank_master.csv"
    old = {}
    if target.is_file():
        with target.open(encoding="utf8", newline="") as stream:
            old = {r["source_url"]: r for r in csv.DictReader(stream)}
    fetched = 0
    rows = []
    for idx, symbol in enumerate(symbols, 1):
        url = urls[symbol]
        # BIZ identifiers label the team's configured universe. Keep them when a ticker changes.
        row = dict(old.get(url) or dict(bank_id=f"BIZ-B{idx:03}", security_id=f"VSDC-{url.rsplit('/',1)[1]}"))
        row.update(symbol=symbol, subindustry="Banking", source_url=url)
        try:
            if fetched:
                time.sleep(1.1)
            fetched += 1
            with urlopen(url, timeout=15) as response:
                if response.url != url:
                    raise ValueError("Unexpected profile redirect")
                values = identify(response.read(700_000), symbol)
            if values["issuer_url"]:
                time.sleep(1.1)
                fetched += 1
                with urlopen(values["issuer_url"], timeout=15) as response:
                    if response.url.split("?")[0] not in {values["issuer_url"], values["issuer_url"].replace("/id/","/vi/id/")}:
                        raise ValueError("Unexpected issuer redirect")
                    issuer = Labels()
                    issuer.feed(response.read(700_000).decode("utf-8-sig"))
                if issuer.value("Tên đầy đủ:").casefold() != values["name_vi"].casefold():
                    raise ValueError("Issuer identity differs from security profile")
                for field,label in (("short_name","Tên viết tắt:"),("name_en","Tên tiếng anh:")):
                    try:
                        label_value = issuer.value(label)
                    except (ValueError, StopIteration):
                        continue
                    if not label_value.endswith(":"):
                        values[field] = label_value
            row.update(values, verified_on=datetime.now(timezone.utc).date().isoformat(),
                       verification_status="VERIFIED_IDENTITY")
        except (OSError, ValueError, StopIteration) as exc:
            row["verification_status"] = "REVIEW_REQUIRED"
            if isinstance(exc, HTTPError) and exc.code in (401,403,429):
                raise RuntimeError("Publisher denied or rate-limited profile verification") from exc
        rows.append(row)
    for key in ("bank_id", "security_id", "symbol"):
        if len({r[key] for r in rows}) != len(rows):
            raise ValueError("Duplicate issuer or security identifier")
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    atomic_write(target, stream.getvalue().encode("utf8"))
    return {"issuers": len(rows), "checked": fetched, "verified": sum(r["verification_status"]=="VERIFIED_IDENTITY" for r in rows)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(refresh()))

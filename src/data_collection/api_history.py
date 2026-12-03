"""Native-frequency availability discovery and verified historical-window reuse."""
import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

from . import norges_fx, wdi
from .macro_http import Archive


def stored(archive, url):
    digest = archive.index[url]["sha256"]
    payload = (archive.path / "objects" / digest).read_bytes()
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("Cached source checksum mismatch")
    budget = getattr(archive, "budget", None)
    if budget:
        budget.record(urlsplit(url).hostname, cache_hits=1)
    return payload


class History:
    def __init__(self, archive, today, *, discovery=None, start_year=None):
        self.archive = archive
        self.discovery = discovery if discovery is not None else Archive(archive.path / "availability")
        self.today = today
        self.start_year = start_year
        self.inputs = {}
        self.axes = {}

    def bounds(self, url):
        """Discovery is operational evidence with its own index and rights boundary."""
        return self.discovery.get(url, max_bytes=1_000_000)

    def axis(self, spec):
        db, freq = spec["database_id"], spec["frequency"]
        if db not in self.axes:
            url = f"https://api.worldbank.org/v2/sources/{db}/time?format=json&per_page=2500"
            data = json.loads(self.bounds(url))
            source, = data["source"]
            concept, = source["concept"]
            variables = concept["variable"]
            if (source["id"] != db or concept["id"] != "time" or int(data["pages"]) != 1
                    or int(data["page"]) != 1 or len(variables) != int(data["total"])):
                raise ValueError("Incomplete World Bank database time dimension")
            self.axes[db] = url, [r["value"] for r in variables]
        url, periods = self.axes[db]
        tokens = sorted(p for p in periods if re.fullmatch(wdi._PERIODS[freq][0], p))
        if not tokens or len(tokens) != len(set(tokens)):
            raise ValueError("Invalid World Bank native-frequency time dimension")
        return url, tokens

    def window(self, spec, lo, hi, *, cached=False):
        origins, editions = {}, set()
        def get(url):
            data = stored(self.archive, url) if cached else self.archive.get(url)
            edition = json.loads(data)[0]["lastupdated"]
            date.fromisoformat(edition)
            editions.add(edition)
            origins[url] = self.archive.index[url]["sha256"]
            return data
        values = wdi.fetch_window(spec, lo, hi, get)
        if len(editions) != 1:
            raise ValueError("Mixed World Bank editions")
        return {p:(v, tuple(origins)) for p,v in values}, editions.pop()

    def levels(self, spec, full):
        key = spec["endpoint"], full
        if key in self.inputs:
            return self.inputs[key]
        evidence_url, axis = self.axis(spec)
        if self.start_year:
            axis = [p for p in axis if int(p[:4]) >= self.start_year]
            if not axis:
                raise ValueError("No publisher periods within the requested collection scope")
        freq = spec["frequency"]
        as_token = lambda p: p if freq == "A" else p.replace("-Q","Q") if freq == "Q" else p.replace("-","M")
        # These local overlap lengths also supply exact prior-year inputs for derived growth.
        tail = {"A":3, "Q":6, "M":15}[freq]
        first, last = axis[max(0,len(axis)-tail)], axis[-1]
        values, edition = self.window(spec, first, last)
        windows = {(first,last)}
        if full:
            wanted = set(axis)
            covered = {p for p in axis if first <= p <= last}
            pattern = (re.escape(spec["endpoint"]) + r"&date=([^:&]+):([^&]+)&per_page=1000&page=1$")
            # A cached tail requested through December may have been delivered before the
            # latest release. Reuse only data pages bearing the just-verified database edition.
            candidates = []
            for url in self.archive.index:
                m = re.fullmatch(pattern, url)
                if m and all(re.fullmatch(wdi._PERIODS[freq][0], v) for v in m.groups()):
                    candidates.append((m[1],m[2],url))
            for lo, hi, url in sorted(candidates):
                add = {p for p in wanted - covered if lo <= p <= hi}
                if not add:
                    continue
                try:
                    if json.loads(stored(self.archive, url))[0]["lastupdated"] != edition:
                        continue
                    incoming, _ = self.window(spec,lo,hi,cached=True)
                except (KeyError, OSError, ValueError):
                    continue
                if any(values[p][0] != obj[0] for p,obj in incoming.items() if p in values):
                    raise ValueError("Conflicting archived values in the same World Bank edition")
                values.update({p:o for p,o in incoming.items() if p not in values})
                covered.update(add)
                windows.add((lo,hi))
            uncovered = [i for i,p in enumerate(axis) if p not in covered]
            while uncovered:
                i = 1
                while i < len(uncovered) and uncovered[i] == uncovered[i-1]+1:
                    i += 1
                lo, hi = axis[uncovered[0]],axis[uncovered[i-1]]
                incoming, vintage = self.window(spec,lo,hi)
                if vintage != edition:
                    raise ValueError("Database release changed across historical windows")
                values.update(incoming)
                windows.add((lo,hi))
                uncovered=uncovered[i:]
            if wanted - {as_token(p) for p in values}:
                raise ValueError("Time-axis coordinates absent from complete World Bank response")
        evidence = {evidence_url:self.discovery.index[evidence_url]["sha256"]}
        extent = dict(status="COMPLETE" if full else "INCREMENTAL",
                      method="Publisher database time dimension and native, paginated indicator responses",
                      source_edition=edition, axis_first=axis[0], axis_last=axis[-1], evidence=evidence,
                      checked_at=self.today.isoformat(), windows=sorted(windows))
        if self.start_year:
            extent["collection_start_year"] = self.start_year
        self.inputs[key] = values, extent
        return values, extent

    def collect(self, spec, full):
        if spec.get("extraction_method") == "api_cross_rate":
            return self.fx(spec,full)
        parent = next(s for s in wdi.SERIES if s["code"] == spec["parent_code"]) if "parent_code" in spec else spec
        levels, proof = self.levels(parent, full)
        batches = defaultdict(list)
        for p, (v, origins) in levels.items():
            if proof.get("collection_start_year") and int(p[:4]) < proof["collection_start_year"]:
                continue  # Earlier cached inputs can support growth at the boundary.
            if "lag" in spec:
                previous = wdi.previous_period(p,spec["frequency"],spec["lag"])
                if previous not in levels:
                    if not full or int(previous[:4]) < proof.get("collection_start_year", 0):
                        continue  # Prior observation outside the bounded request is not a withdrawal.
                    v = None
                else:
                    prior, refs = levels[previous]
                    origins = tuple(dict.fromkeys((*origins,*refs)))
                    v = (None if v is None or prior is None or prior <= 0 else
                         ((Decimal(v)/Decimal(prior)-1)*100).quantize(Decimal("0.000001")))
            batches[origins].append((p,v))
        return batches, dict(proof)

    def fx(self, spec, full):
        urls = [spec["endpoint"]+"&"+k+"NObservations=1" for k in ("first","last")]
        bounds = []
        for url in urls:
            rows = list(csv.DictReader(io.StringIO(self.bounds(url).decode("utf-8-sig")),delimiter=";"))
            if len(rows) != 2 or {r["BASE_CUR"] for r in rows} != {"USD","VND"}:
                raise ValueError("Incomplete FX series bounds")
            if any((r["QUOTE_CUR"],r["TENOR"],r["FREQ"],r["COLLECTION"],r["UNIT_MULT"]) !=
                   ("NOK","SP","B","C",norges_fx.MULTIPLIERS[r["BASE_CUR"]]) for r in rows):
                raise ValueError("Invalid dimensions in FX bounds")
            bounds.append([date.fromisoformat(r["TIME_PERIOD"]) for r in rows])
        first,last=max(bounds[0]),min(bounds[1])
        if first > last or last > self.today:
            raise ValueError("Invalid common FX coverage")
        tail = max(first, last-timedelta(days=14))
        ranges = []
        covered_until = first-timedelta(days=1)
        if full:
            pattern = re.escape(spec["endpoint"]) + r"&startPeriod=([0-9-]+)&endPeriod=([0-9-]+)$"
            for url in sorted(self.archive.index):
                m = re.fullmatch(pattern, url)
                if not m or m[1] > (covered_until + timedelta(days=1)).isoformat():
                    continue
                old = norges_fx.quotes(stored(self.archive,url))
                # A query ending in the future only covers dates actually returned at download time.
                hi = min(tail-timedelta(days=1), date.fromisoformat(max(old)))
                if hi > covered_until:
                    ranges.append((url,covered_until+timedelta(days=1),hi,old))
                    covered_until = hi
                if covered_until >= tail-timedelta(days=1):
                    break
        start = covered_until+timedelta(days=1) if full else tail
        live = f"{spec['endpoint']}&startPeriod={start}&endPeriod={last}"
        ranges.append((live,start,last,norges_fx.quotes(self.archive.get(live))))
        batches = defaultdict(list)
        actual = set()
        for url, lo, hi, rows in ranges:
            for p, pair in rows.items():
                if not lo.isoformat() <= p <= hi.isoformat():
                    continue
                value, reference = norges_fx.observation(p,pair)
                batches[(url,)].append((p,value,"",url,"","",reference))
                if value is not None:
                    actual.add(p)
        if last.isoformat() not in actual or (full and first.isoformat() not in actual):
            raise ValueError("FX tail unavailable in the verified date window")
        proof = dict(status="COMPLETE" if full else "INCREMENTAL", checked_at=self.today.isoformat(),
                     method="Intersection of official first and last series observations",
                     axis_first=first.isoformat(),axis_last=last.isoformat(),
                     evidence={u:self.discovery.index[u]["sha256"] for u in urls},
                     windows=[(str(lo), str(hi)) for _,lo,hi,_ in ranges])
        return batches, proof

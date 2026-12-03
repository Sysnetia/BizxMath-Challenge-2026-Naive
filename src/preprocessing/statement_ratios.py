"""Calculate period- and scope-matched ratios only from locally normalized issuer cells."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import json

from .bank_benchmarks import DENOMINATORS


def calculate(rows):
    groups = defaultdict(dict)
    for row in rows:
        if row["validation_status"] != "VALIDATED_LOCAL" or row["unit"] != "million_VND":
            continue
        key = row["symbol"], row["statement_scope"], row["period_end"], row["period_basis"]
        if row["field"] in groups[key]:
            raise ValueError("Duplicate normalized statement key")
        groups[key][row["field"]] = row

    ratios = []
    for symbol, scope, end in sorted({key[:3] for key in groups}):
        dt = date.fromisoformat(end)
        if dt.month not in (3, 6, 9, 12) or dt.day != (30 if dt.month in (6, 9) else 31):
            continue
        year_end = dt.month == 12
        period = str(dt.year) if year_end else f"{dt.year}-Q{(dt.month + 2) // 3}"
        balance = groups.get((symbol, scope, end, "balance"), {})
        last = groups.get((symbol, scope, dt.replace(year=dt.year-1).isoformat(), "balance"), {})
        annual = groups.get((symbol, scope, end, "FY"), {}) if year_end else {}

        def add(code, basis, definition, num, den, refs):
            if den <= 0 or (code in {"CASA", "NPL"} and (num < 0 or num > den)):
                return
            locators = [f"{r['document_id']}@{r['original_sha256']}:p{r['page']}t{r['table']}r{r['row']}c{r['column']}" for r in refs]
            ratios.append(dict(bank=symbol, period=period, statement_scope=scope, basis=basis, indicator_code=code,
                               definition_id=definition, value_pct=float(100*num/den), denominator_type=DENOMINATORS[code],
                               numerator_vnd_bn=float(num/1000), denominator_vnd_bn=float(den/1000),
                               input_ref=json.dumps(locators, ensure_ascii=False), usage_status="local_research_only"))

        def val(row):
            return Decimal(row["value"])

        # End-of-period ratios have identical period and reporting scope on both sides.
        for metric, top, bottom in (("CASA","casa","deposits"),("NPL","npl","loans"),("CAR","regulatory_capital","rwa")):
            if top in balance and bottom in balance:
                a,b = balance[top],balance[bottom]
                add(metric,"end",f"{top}/{bottom}",val(a),val(b),[a,b])
        for metric, field in (("CREDIT_GROWTH","loans"),("DEPOSIT_GROWTH","deposits")):
            if field in balance and field in last:
                a,b = balance[field],last[field]
                add(metric,"yoy",f"{field}_yoy",val(a)-val(b),val(b),[a,b])
        if "opex" in annual and "toi" in annual:
            a,b = annual["opex"],annual["toi"]
            add("CIR","fy","abs(opex)/toi",abs(val(a)),val(b),[a,b])
        for metric, income, base in (("ROA","pat","assets"),("ROE","pat","equity"),("NIM","nii","earning_assets")):
            if income not in annual:
                continue
            a = annual[income]
            if metric == "NIM" and "average_earning_assets" in annual:
                b = annual["average_earning_assets"]
                add(metric,"fy","nii/reported_period_average_earning_assets",val(a),val(b),[a,b])
            elif base in last and base in balance:
                b,c = last[base],balance[base]
                add(metric,"fy",f"{income}/two_endpoint_mean_{base}",val(a),(val(b)+val(c))/2,[a,b,c])
    return ratios

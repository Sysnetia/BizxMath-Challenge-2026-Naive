"""Validate the bank owners' corrected annual workbook against its source and revision sheets."""
from collections import defaultdict
from math import isclose, isfinite


# The workbook's derived rows name a formula instead of an OCR table. A match
# requires independently located components in the same bank-year and source table.
DERIVATIONS = {
    "npl": ("Nợ nhóm 3 + nợ nhóm 4 + nợ nhóm 5", ("debt_3", "debt_4", "debt_5")),
    "toi": ("LN trước dự phòng + trị tuyệt đối chi phí hoạt động", ("ppop", "opex")),
    "ppop": ("Tổng thu nhập hoạt động − trị tuyệt đối chi phí hoạt động", ("toi", "opex")),
}


def located(entry):
    return (isinstance(entry["document"], str) and entry["document"].strip().casefold() != "bctc gốc"
            and bool(entry["document"].strip()) and entry["table"] is not None
            and entry["line"] is not None and bool(entry["evidence"]))


def derived_evidence(field, amount, matching, components):
    """Resolve a named aggregate from unique component rows without circular derivation."""
    spec = DERIVATIONS.get(field)
    if not spec or not any(str(e["evidence"]).strip() == spec[0] for e in matching):
        return None
    selected = []
    for name in spec[1]:
        rows = [e for e in components(name) if located(e) and e["value"] is not None]
        if len(rows) != 1 or not isfinite(float(rows[0]["value"])):
            return None
        selected.append(rows[0])
    if (len({(r["document"], r["table"]) for r in selected}) != 1
            or len({r["line"] for r in selected}) != len(selected)):
        return None
    values = [r["value"] for r in selected]
    if field == "npl":
        if min(values) < 0:
            return None
        result = sum(values)
    elif field == "toi":
        result = values[0] + abs(values[1])
    else:
        result = values[0] - abs(values[1])
    return selected if _equal(result, amount) else None


def _equal(left, right):
    if left is None or right is None:
        return left is right
    return isclose(float(left), float(right), rel_tol=0, abs_tol=1e-7)


def audit_workbook(path, owners, corrections):
    """Return annual facts in million VND, excluding disputed fields, with cell-level findings."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    import pandas as pd

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["BCTC"]
        it = iter(sheet.values)
        header = next(it)
        fields = [owners.FIELDS[name] for name in header]
        if len(fields) != len(set(fields)) or set(fields) != set(owners.FIELDS.values()):
            raise ValueError("Unexpected BCTC columns")
        original = pd.DataFrame(it, columns=fields)
        lookup = defaultdict(list)
        names = dict(owners.FIELDS, **{f"Nợ nhóm {n}": f"debt_{n}" for n in (3, 4, 5)})
        for lookup_row, cells in enumerate(list(workbook["Tra cứu"].values)[1:], 2):
            symbol, year, name, value, status, source, table, line, evidence = cells
            if name in names:
                lookup[symbol, year, names[name]].append(dict(
                    field=names[name], value=value, document=source, table=table,
                    line=line, evidence=evidence, lookup_row=lookup_row))
        revisions = list(workbook["Nhật ký hiệu chỉnh"].values)
    finally:
        workbook.close()

    owners.require_unique(original, ["symbol", "fiscal_year"], "BCTC")
    if set(original.symbol) - set(owners.BANKS):
        raise ValueError("Unknown bank in annual workbook")
    owners.require_unique(corrections, ["symbol", "fiscal_year", "field"], "corrections")
    written = {(r[1], r[2], r[3]): r for r in revisions[1:]}
    expected = {(r.symbol, r.fiscal_year, r.field): r for r in corrections.itertuples()}
    if len(written) != len(revisions)-1 or written.keys() != expected.keys():
        raise ValueError("Workbook revision sheet differs from the owners' correction ledger")

    clean = original.copy()
    findings = []
    lineage = []
    sheet_coordinates = {field: get_column_letter(j) for j, field in enumerate(fields, 1)}
    for idx, row in original.iterrows():
        bank, year = row["symbol"], int(row["fiscal_year"])
        def hold(field, code):
            clean.loc[idx, field] = float("nan")
            findings.append(dict(symbol=bank, fiscal_year=year, field=field, rule=code,
                                 source_ref=f"BCTC!{sheet_coordinates[field]}{idx + 2}"))
        for field in fields:
            if field in ("symbol", "fiscal_year"):
                continue
            key = bank, year, field
            value = row[field]
            reference = dict(symbol=bank, fiscal_year=year, field=field, cell=f"BCTC!{sheet_coordinates[field]}{idx+2}")
            if key in expected:
                rec = expected[key]
                logged = written[key]
                if (logged[0] != f"{sheet_coordinates[field]}{idx+2}" or
                    not _equal(logged[4], None if pd.isna(rec.old_value) else rec.old_value) or
                    not _equal(logged[5], None if pd.isna(rec.new_value) else rec.new_value) or
                    not _equal(None if pd.isna(value) else value, logged[5]) or
                    rec.unit != "million_VND" or not isinstance(rec.source, str) or not rec.source.strip() or
                    tuple(logged[6:10]) != (rec.unit, rec.source, rec.evidence, rec.scope)):
                    hold(field, "CORRECTION_LEDGER_MISMATCH")
                else:
                    lineage.append({**reference, "method": "owners_correction", "document": rec.source,
                                    "correction_key": f"{bank}/{year}/{field}", "scope": rec.scope})
                continue
            if pd.isna(value):
                continue
            if not isfinite(value):
                hold(field, "NONFINITE_FACT")
                continue
            matching = [r for r in lookup[key] if r["value"] is not None and _equal(r["value"], value)]
            if not matching:
                hold(field, "EVIDENCE_VALUE_MISMATCH")
                continue
            rows = [r for r in matching if located(r)]
            method = "located_workbook_evidence"
            if not rows:
                rows = derived_evidence(field, value, matching, lambda name: lookup[bank, year, name])
                method = "reconciled_components"
            if rows:
                locators = [{k: r[k] for k in ("field", "document", "table", "line", "lookup_row")} for r in rows]
                lineage.append({**reference, "method": method, "inputs": locators})
            else:
                hold(field, "DOCUMENT_LOCATOR_MISSING")
        # Comparisons are restricted to same-period facts in the same workbook row.
        for part, total in (("npl", "loans"), ("casa", "deposits")):
            if row[part] < 0 or row[part] > row[total]:
                hold(part, "COMPONENT_OUTSIDE_BALANCE")
        if not any(pd.isna(row[f]) for f in ("ppop", "toi", "opex")):
            # Each reported integral line is rounded to the nearest million VND.
            if abs(row.ppop - (row.toi - abs(row.opex))) > 2:
                for field in ("ppop", "toi", "opex"):
                    hold(field, "PREPROVISION_IDENTITY")
    return clean, findings, len(written), lineage

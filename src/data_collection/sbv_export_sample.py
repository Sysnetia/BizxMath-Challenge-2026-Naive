"""Inspect an official JSON sample locally. All values keep the scale of the source field."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import json
import re


FIELDS = {
    404: {"Lãi suất bình quân liên ngân hàng (%/năm)": "%/year as labelled",
          "Doanh số giao dịch (tỷ đồng)": "billion VND"},
    403: {"Mức lãi suất (%)": "% as labelled"},
    382: {"Số dư tổng cộng": "billion VND", "Tốc độ tăng giảm tổng cộng": "% YTD as reported"},
    354: {"Số dư tiền gửi của các tổ chức kinh tế (TCKT)": "billion VND",
          "Số dư tiền gửi của dân cư": "billion VND",
          "Tốc độ tăng/giảm tiền gửi của các TCKT (%)": "% YTD as labelled",
          "Tốc độ tăng/giảm tiền gửi của dân cư (%)": "% YTD as labelled"},
    353: {"Số dư tổng phương tiện thanh toán": "billion VND",
          "Tốc độ tăng/giảm tổng phương tiện thanh toán (%)": "% YTD as labelled"},
    363: {"Tỷ lệ nợ xấu theo quý": "source ratio; scale requires confirmation"},
}
FREQUENCY = {404: "D", 403: "event", 382: "M", 354: "M", 353: "M", 363: "Q"}
MONTHLY_META = {"stmt_nm", "bas_day", "stmt_sts_num", "stmt_ver_num", "stmt_updt_dt", "Ghi chú"}
CONTEXT = {
    404: {"Kỳ hạn", "Ngày cơ sở (ngày áp dụng)", "Ngày áp dụng", "Số phiên bản",
          "Nội dung chú thích theo kỳ hạn", "Ký hiệu chú thích theo kỳ hạn", "Ghi chú chung"},
    403: {"Loại lãi suất", "Ngày áp dụng", "Văn bản quyết định"},
    382: {"Tiêu đề bản ghi", "Ngày ghi dữ liệu"}, 354: MONTHLY_META, 353: MONTHLY_META,
    363: {"Tiêu đề bản ghi", "Quý nợ xấu", "Ngày trong tháng"},
}
NOTES = {
    404: "Currency of the interbank rate is unspecified. Footnoted keys require interpretation.",
    403: "Event date is the effective date. A later snapshot alone does not prove continued applicability.",
    382: "Month from title. Source growth is YTD. Record-entry date and revisions are retained in raw.",
    354: "Resident and economic-organization deposits are separate. Status codes and the October 2025 "
         "classification change require review before comparison or release.",
    353: "M2 uses the monthly SBV definition. Review status codes and the methodological break "
         "reported from October 2025 before comparing periods.",
    363: "Only quarterly field assessed. Preserve the source ratio; confirm percentage scale before use.",
}


def _day(value):
    text = str(value).strip()
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", text):
        d, m, y = map(int, text.split("/"))
        return date(y, m, d).isoformat()
    if re.fullmatch(r"\d{8}|\d{4}-\d{2}-\d{2}(?:T\d{2}:.*)?", text):
        return date.fromisoformat(text.split("T")[0]).isoformat()
    raise ValueError("Unrecognized day")


def _period(ds, row):
    if ds == 403:
        return _day(row["Ngày áp dụng"])
    if ds == 404:
        return _day(row["Ngày cơ sở (ngày áp dụng)"])
    title = str(row["stmt_nm" if ds in (353, 354) else "Tiêu đề bản ghi"]).casefold()
    marker = r"(?:quý|q)\s*([1-4]|iv|iii|ii|i)" if ds == 363 else r"(?:tháng|thg|t)\.?\s*(0?[1-9]|1[0-2])"
    periods = re.findall(r"\b" + marker + r"\s*(?:năm|[./-])\s*((?:19|20)\d{2})\b", title)
    if len(set(periods)) != 1:
        raise ValueError("Missing or ambiguous reference period in title")
    token, year = periods[0]
    if ds == 363:
        quarter = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}.get(token, token)
        return f"{year}-Q{quarter}"
    return f"{year}-{int(token):02d}"


def _amount(ds, value):
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError("Missing source value")
    if ds == 382 and isinstance(value, str):
        # Only the credit export documents Vietnamese text-number separators.
        text = value.strip()
        if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?", text):
            raise ValueError("Unexpected locale number")
        value = text.replace(".", "").replace(",", ".")
    elif not isinstance(value, (int, Decimal)) or isinstance(value, bool):
        raise ValueError("Expected JSON number")
    number = Decimal(value)
    if not number.is_finite():
        raise ValueError("Non-finite number")
    return number


def _plain(value):
    return format(value, "f")


def inspect_sample(dataset_id: int, payload: bytes) -> dict:
    """Count distinct native period/dimension/field keys and retain one-based raw locators."""
    if dataset_id not in FIELDS:
        raise ValueError("Unsupported SBV sample dataset")
    records = json.loads(payload.decode("utf-8-sig"), parse_float=Decimal)
    if not isinstance(records, list):
        raise ValueError("Expected a JSON array of export rows")
    fields = FIELDS[dataset_id]
    required = CONTEXT[dataset_id] | fields.keys()
    schema, seen = set(), set()
    groups = defaultdict(lambda: defaultdict(list))
    held, periods = set(), set()
    review = []
    dimensions = {403: "Loại lãi suất", 404: "Kỳ hạn"}
    for index, row in enumerate(records, 1):
        if not isinstance(row, dict) or not required <= row.keys():
            raise ValueError(f"SBV {dataset_id}: required fields missing at row {index}")
        schema.update(row)
        # Include all source metadata in the full-row duplicate check.
        fingerprint = json.dumps(row, sort_keys=True, ensure_ascii=False,
                                 default=lambda x: {"$number": _plain(x)})
        seen.add(fingerprint)
        try:
            period = _period(dataset_id, row)
        except ValueError as exc:
            review.append({"row": index, "reason": str(exc)})
            continue
        dimension = ""
        if dataset_id in dimensions:
            label = row[dimensions[dataset_id]]
            if not isinstance(label, str) or not label.strip():
                review.append({"row": index, "reason": "Missing rate type or tenor"})
                continue
            dimension = " ".join(label.split())
        qualification = ""
        if dataset_id == 404 and any(row[k] for k in (
                "Ký hiệu chú thích theo kỳ hạn", "Nội dung chú thích theo kỳ hạn", "Ghi chú chung")):
            qualification = "Check referenced period or scope of interbank footnote"
        if dataset_id == 403 and not row["Văn bản quyết định"]:
            qualification = "Missing policy-decision reference"
        if qualification:
            review.append({"row": index, "reason": qualification})
        for field, unit in fields.items():
            value = row[field]
            if value is None or value == "":
                review.append({"row": index, "field": field, "reason": "Missing source value"})
                continue
            key = (period, dimension, field)
            try:
                number = _amount(dataset_id, value)
                if unit == "billion VND" and number < 0:
                    raise ValueError("Negative balance or volume")
            except (ValueError, InvalidOperation) as exc:
                review.append({"row": index, "field": field, "reason": str(exc)})
                held.add(key)
                continue
            periods.add(period)
            groups[key][number].append(index)
            if qualification:
                held.add(key)
    observations, conflicts = [], []
    for (period, dim, field), variants in sorted(groups.items()):
        entry = {"period": period, "dimension": dim, "field": field}
        if len(variants) > 1:
            entry["variants"] = [{"value": _plain(v), "rows": rows} for v, rows in sorted(variants.items())]
            conflicts.append(entry)
        elif (period, dim, field) not in held:
            value, rows = next(iter(variants.items()))
            observations.append(dict(entry, value=_plain(value), rows=rows))
    return {"schema": sorted(schema), "raw_count": len(records), "exact_duplicate_rows": len(records) - len(seen),
            "frequency": FREQUENCY[dataset_id], "unique_candidate_keys": len(groups),
            "unambiguous_observations": len(observations), "conflicting_keys": len(conflicts),
            "earliest_period": min(periods, default=None), "latest_period": max(periods, default=None),
            "fields": fields.copy(), "notes": NOTES[dataset_id], "observations": observations,
            "conflicts": conflicts, "review": review}

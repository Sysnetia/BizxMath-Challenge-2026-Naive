"""Manually verified public SBV facts, with a link for each observation."""

import json
from datetime import date
from pathlib import Path


_REGISTRY_PATH = Path(__file__).resolve().parents[2] / "data/legacy/phase2/metadata/official_sources.json"
_REGISTRY = json.loads(_REGISTRY_PATH.read_text(encoding="utf-8")) if _REGISTRY_PATH.is_file() else None



def _spec(source, code, field, frequency, definition):
    return {
        "code": code, "series_id": field, "source": source["source"],
        "frequency": frequency, "unit": "% per annum", "scope": "macro",
        "definition": definition, "license_url": source["license_url"],
        "attribution": source["attribution"], "rights_status": source["rights_status"],
        "update_method": source["update_method"],
        "cloud_reviewed_facts": source.get("cloud_reviewed_facts", False),
        "observation_type": "rate_effective" if frequency == "event" else "rate_daily_average",
        "rights_checked_on": source.get("rights_checked_on", _REGISTRY["checked_on"]),
        "abnormality_check": "Đối chiếu với mức ghi trong thông báo hoặc bảng gốc cho đúng kỳ và công cụ.",
    }


SERIES = []
if _REGISTRY is not None:
    _LEDGER = _REGISTRY["ledger"]
    _SNAPSHOT = _REGISTRY["interbank_snapshot"]
    SERIES = [
        _spec(_LEDGER, "sbv_refinancing_rate_event", "refinancing", "event",
              "Lãi suất tái cấp vốn do NHNN quy định cho các tổ chức tín dụng, tại ngày quyết định có hiệu lực."),
        _spec(_LEDGER, "sbv_rediscount_rate_event", "rediscount", "event",
              "Lãi suất tái chiết khấu do NHNN quy định, tại ngày quyết định có hiệu lực."),
        _spec(_LEDGER, "sbv_overnight_facility_rate_event", "overnight_facility", "event",
              "Lãi suất NHNN cho tổ chức tín dụng vay qua đêm trong thanh toán điện tử liên ngân hàng "
              "và bù đắp thiếu hụt vốn trong thanh toán bù trừ, tại ngày quyết định có hiệu lực."),
        _spec(_SNAPSHOT, "sbv_interbank_overnight_d", "overnight", "D",
              "Lãi suất bình quân qua đêm trên thị trường liên ngân hàng theo ngày áp dụng của NHNN. "
              "Tham chiếu phương pháp bình quân ngày theo doanh số giao dịch. "
              "Các ngày công bố đã đối chiếu thủ công, lịch sử còn gián đoạn."),
    ]

    for tenor, label in {"1w": "1 tuần", "2w": "2 tuần", "1m": "1 tháng",
                         "3m": "3 tháng", "6m": "6 tháng", "9m": "9 tháng"}.items():
        SERIES.append(_spec(
            _SNAPSHOT, f"sbv_interbank_{tenor}_d", tenor, "D",
            f"Lãi suất giao dịch liên ngân hàng bình quân ngày, kỳ hạn {label}. "
            "Đối chiếu theo ngày áp dụng; xem ghi chú về đồng tiền và doanh số trong sổ nguồn.",
        ))


def fetch(series, start_year, end_year, get):
    """Read individual facts from the local register; websites are never crawled."""
    if _REGISTRY is None:
        raise FileNotFoundError(_REGISTRY_PATH)
    policy = series["source"] == _LEDGER["source"]
    records = _LEDGER["decisions"] if policy else _SNAPSHOT["observations"]
    date_key = "effective" if policy else "date"
    observations = []
    for record in records:
        period = record[date_key]
        if series["series_id"] in record and start_year <= int(period[:4]) <= end_year:
            observations.append((period, record[series["series_id"]], record.get("published_at"),
                                 record["url"], record.get("page")))
    return observations


def policy_intervals(start=date(2015, 1, 1)):
    """Effective SBV decision intervals, with exclusive end and last review date."""
    if _REGISTRY is None:
        raise FileNotFoundError(_REGISTRY_PATH)
    decisions = sorted(_LEDGER["decisions"], key=lambda d: d["effective"])
    effective = [date.fromisoformat(d["effective"]) for d in decisions]
    reviewed = date.fromisoformat(_LEDGER["reviewed_through"])
    if not effective or len(set(effective)) != len(effective) or effective[-1] > reviewed:
        raise ValueError("Invalid decision dates or stale review boundary")
    for i, decision in enumerate(decisions):
        end = effective[i + 1] if i + 1 < len(effective) else None
        if (end is not None and end <= start) or start > reviewed:
            continue
        for series in SERIES:
            if series["frequency"] == "event" and series["source"] == _LEDGER["source"]:
                yield dict(code=series["code"], valid_from=max(start, effective[i]).isoformat(),
                           valid_until_exclusive=end.isoformat() if end else "",
                           value=decision[series["series_id"]], unit=series["unit"],
                           decision=decision["decision"], decision_effective=decision["effective"],
                           published_at=decision.get("published_at", ""), source_url=decision["url"],
                           reviewed_through=reviewed.isoformat())

"""Manually verified public SBV facts, with a link for each observation."""

import json
from pathlib import Path


_REGISTRY_PATH = Path(__file__).resolve().parents[2] / "data/metadata/official_sources.json"
_REGISTRY = json.loads(_REGISTRY_PATH.read_text(encoding="utf-8"))
_LEDGER = _REGISTRY["ledger"]
_SNAPSHOT = _REGISTRY["interbank_snapshot"]


def _spec(source, code, field, frequency, definition):
    return {
        "code": code, "series_id": field, "source": source["source"],
        "frequency": frequency, "unit": "% per annum", "scope": "macro",
        "definition": definition, "license_url": source["license_url"],
        "attribution": source["attribution"], "rights_status": source["rights_status"],
        "update_method": source["update_method"],
        "observation_type": "rate_effective" if frequency == "event" else "rate_daily_average",
        "rights_checked_on": _REGISTRY["checked_on"],
        "abnormality_check": "Đối chiếu với mức ghi trong thông báo hoặc bảng gốc cho đúng kỳ và công cụ.",
    }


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


def fetch(series, start_year, end_year, get):
    """Read individual facts from the local register; websites are never crawled."""
    policy = series["source"] == _LEDGER["source"]
    records = _LEDGER["decisions"] if policy else _SNAPSHOT["observations"]
    date_key = "effective" if policy else "date"
    observations = []
    for record in records:
        period = record[date_key]
        if start_year <= int(period[:4]) <= end_year:
            observations.append((period, record[series["series_id"]], record.get("published_at"),
                                 record["url"], record.get("page")))
    return observations

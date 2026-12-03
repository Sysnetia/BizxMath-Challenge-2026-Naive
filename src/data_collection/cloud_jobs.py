"""Bounded jobs for an ephemeral runner. Only FX staging can write remote data."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import azure_sync as blob
from . import macro_collector as macro
from . import norges_fx


MAX_FX_BYTES = 128 * 1024
MAX_RECEIPT = 4096
FX_OBJECTS = blob.PREFIX + "fx-staging/objects/"
FX_CHECKPOINTS = "pipeline-state/norges-fx/"


def check_snapshot(service, publication):
    """Verify manifest bytes, path allowlist and both published views' remote properties."""
    result, _ = verified_snapshot(service, publication)
    return result


def verified_snapshot(service, publication, byte_limit=blob.MAX_SNAPSHOT_BYTES):
    digest = publication["snapshot_sha256"]
    if not blob.DIGEST.fullmatch(digest):
        raise ValueError("Invalid release digest")
    client = service.get_blob_client("metadata", blob.PREFIX + "snapshots/" + digest + ".json")
    content = blob.verified_read(client, digest, min(byte_limit, blob.MAX_SNAPSHOT_BYTES))
    document = json.loads(content)
    if document["owner"] != blob.OWNER or document["version"] != 3:
        raise ValueError("Unexpected publication format")
    entries = {}
    for item in document["files"]:
        path = item["path"]
        if (path in entries or item["container"] != blob.route(path)
                or not blob.DIGEST.fullmatch(item["sha256"])
                or type(item["size"]) is not int or item["size"] < 0):
            raise ValueError("Invalid file in published manifest")
        entries[path] = item
    if set(publication["views"]) != {"mvp", "supporting"}:
        raise ValueError("Incomplete publication receipt")
    for layer, view in publication["views"].items():
        path = f"data/processed/{layer}_observations.csv"
        item = entries[path]
        if (view["path"], view["sha256"]) != (path, item["sha256"]):
            raise ValueError("Published view differs from release receipt")
        client = service.get_blob_client("processed", blob.PREFIX + "objects/" + item["sha256"])
        if not blob.info_matches(client.get_blob_properties(), item["sha256"], item["size"]):
            raise ValueError("Published view metadata mismatch")
    return {"status": "VERIFIED", "snapshot": digest, "manifest_entries": len(entries),
            "manifest_bytes_verified": len(content), "view_properties_verified": 2,
            "published_at": publication["published_at"]}, entries


def fetch_window(start, end):
    import requests

    url = norges_fx.SPEC["endpoint"] + f"&startPeriod={start}&endPeriod={end}"
    with requests.get(url, timeout=(8, 20), allow_redirects=False, stream=True) as result:
        if result.status_code != 200:
            raise RuntimeError(f"Norges Bank returned HTTP {result.status_code}")
        payload = bytearray()
        for chunk in result.iter_content(8192):
            if len(payload) + len(chunk) > MAX_FX_BYTES:
                raise ValueError("Norges Bank response exceeds source budget")
            payload.extend(chunk)
    return url, bytes(payload)


def check_checkpoint(service, client, day):
    props = client.get_blob_properties()
    digest = (props.metadata or {}).get("sha256", "")
    if not blob.DIGEST.fullmatch(digest):
        raise ValueError("Invalid FX checkpoint metadata")
    receipt = json.loads(blob.verified_read(client, digest, MAX_RECEIPT))
    raw = receipt["raw_sha256"]
    if (not blob.DIGEST.fullmatch(raw) or receipt["requested_end"] != day
            or receipt["source"] != "norges_fx" or type(receipt["bytes"]) is not int
            or not 0 < receipt["bytes"] <= MAX_FX_BYTES):
        raise ValueError("Invalid FX checkpoint")
    props = service.get_blob_client("raw-data", FX_OBJECTS + raw).get_blob_properties()
    if not blob.info_matches(props, raw, receipt["bytes"]):
        raise ValueError("FX checkpoint lacks its verified original")
    return {"status": "ALREADY_STAGED", "requested_end": day, "raw_sha256": raw}


def stage_fx(service, now, *, limit, fetch=fetch_window, daily_budget=False):
    spec = norges_fx.SPEC
    policy = json.loads(norges_fx.REGISTRY.read_bytes())["operational_sources"]["sources"]["norges_fx"]
    if (policy["mode"] != "scheduled" or not blob.cloud_allowed(spec)
            or not all(spec["permissions"].get(k) is True for k in ("api_collection", "store_api_responses", "process"))):
        raise ValueError("FX staging is outside current source permissions")
    # Preview may inspect the previous eligible window before today's scheduled slot.
    # A durable receipt always follows the source's operational schedule.
    if service is not None and not macro.scheduled_api_due(spec, now, None):
        return {"status": "NOT_DUE"}
    day = now.astimezone(macro.VIETNAM_TZ).date()
    start = day - timedelta(days=13)
    checkpoint = None
    if service is not None:
        checkpoint = service.get_blob_client("metadata", FX_CHECKPOINTS + str(day) + ".json")
        if checkpoint.exists():
            return check_checkpoint(service, checkpoint, str(day))
        if daily_budget:
            # Reserve before contacting the provider. A failed run consumes this day's
            # request; the next eligible window still overlaps the missing date.
            marker = str(day).encode("ascii")
            if limit < len(marker) + MAX_RECEIPT:
                raise ValueError("Insufficient budget for the FX checkpoint")
            attempt = service.get_blob_client("metadata", FX_CHECKPOINTS + "attempts/" + str(day))
            if attempt.exists() or not blob.put(attempt, marker, blob.sha(marker)):
                return {"status": "REQUEST_BUDGET_USED", "requested_end": str(day)}
            limit -= len(marker)
    url, payload = fetch(start, day)
    pairs = norges_fx.quotes(payload)
    if any(not str(start) <= period <= str(day) for period in pairs):
        raise ValueError("FX response exceeds the requested period")
    validated = [period for period, pair in pairs.items() if norges_fx.observation(period, pair)[0] is not None]
    digest = blob.sha(payload)
    receipt = {"version": 1, "source": "norges_fx", "parser": norges_fx.PARSER_VERSION,
               "requested_start": str(start), "requested_end": str(day), "source_url": url,
               "fetched_at": now.isoformat(), "raw_sha256": digest, "bytes": len(payload),
               "latest_validated_period": max(validated), "valid_fixings": len(validated),
               "attribution": spec["attribution"], "rights_url": spec["terms_url"]}
    content = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    if len(content) > MAX_RECEIPT or len(content) + len(payload) > limit:
        raise ValueError("FX staging exceeds transfer budget")
    if service is None:
        return {"status": "PREVIEW", **receipt}
    raw = service.get_blob_client("raw-data", FX_OBJECTS + digest)
    if not raw.exists():
        blob.put(raw, payload, digest)
    blob.verified_read(raw, digest, len(payload))
    blob.put(checkpoint, content, blob.sha(content))
    saved = check_checkpoint(service, checkpoint, str(day))
    return {**saved, "status": "STAGED", "latest_validated_period": max(validated)}


def run(args):
    from azure.core.exceptions import AzureError

    if args.offline or args.snapshot or args.dest or args.reuse_dir:
        raise ValueError("Cloud jobs use a pinned publication or a bounded live FX window")
    try:
        if args.mode == "cloud-check":
            if args.apply:
                raise ValueError("cloud-check is read-only")
            receipt = json.loads((Path(args.data_dir) / "metadata/azure_publication.json").read_bytes())
            with blob.connect(("metadata", "processed")) as service:
                return check_snapshot(service, receipt)
        if args.apply and not args.cost_reviewed:
            raise ValueError("Cloud staging requires a reviewed transfer budget")
        if args.request_budget == 0:
            raise ValueError("The FX source check requires one request")
        now = datetime.now(timezone.utc)
        if not args.apply:
            return stage_fx(None, now, limit=args.max_bytes)
        with blob.connect(("metadata", "raw-data")) as service:
            return stage_fx(service, now, limit=min(args.max_bytes, MAX_FX_BYTES + MAX_RECEIPT), daily_budget=True)
    except AzureError as exc:
        # SDK detail can contain signed request URLs or authentication information.
        raise RuntimeError(f"Azure request failed ({type(exc).__name__})") from None

"""Check only the two approved Drive root records, without listing their contents."""
from http.client import HTTPException, HTTPSConnection
import json
import os
from urllib.parse import urlencode

from .drive_sync import FOLDER, ID, approved_root


def verify_roots(roots, token, connect=HTTPSConnection):
    counts = {"requests": 0, "verified_roots": 0}
    if (not token or len(roots) != 2 or not all(approved_root(r) and ID.fullmatch(r) for r in roots)
            or roots[0] == roots[1]):
        return counts

    query = urlencode({"fields": "id,mimeType,trashed", "supportsAllDrives": "true"})
    connection = connect("www.googleapis.com", timeout=15)
    try:
        for root in roots:
            counts["requests"] += 1
            connection.request("GET", f"/drive/v3/files/{root}?{query}",
                               headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
            with connection.getresponse() as response:
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    break
                body = response.read(2049)
            if len(body) > 2048:
                break
            record = json.loads(body)
            if (not isinstance(record, dict) or set(record) != {"id", "mimeType", "trashed"}
                    or record["id"] != root or record["mimeType"] != FOLDER or record["trashed"] is not False):
                break
            counts["verified_roots"] += 1
    except (HTTPException, OSError, ValueError, RecursionError):
        pass  # Network and parser errors can include private URLs or response text.
    finally:
        connection.close()
    return counts


def main():
    roots = [os.getenv("DRIVE_RAW_ROOT"), os.getenv("DRIVE_OCR_ROOT")]
    counts = verify_roots(roots, os.getenv("DRIVE_METADATA_ACCESS_TOKEN"))
    print(json.dumps(counts))
    return 0 if counts["verified_roots"] == 2 else 1


if __name__ == "__main__":
    raise SystemExit(main())

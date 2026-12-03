"""Serve only original files in the current verified private Drive/Blob edition."""
from contextlib import closing
from functools import lru_cache
import hashlib
import json
from pathlib import PurePosixPath
from tempfile import SpooledTemporaryFile
from urllib.parse import quote

from fastapi import HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask


def entries(payload, expected):
    from src.data_collection import azure_sync, drive_sync, financial_archive
    from src.ingestion.drive_original_archive import GRANT_SCOPE, MEDIA

    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("Wrong private archive manifest")
    manifest = json.loads(payload)
    if (manifest.get("schema_version") != 1 or manifest.get("access") != GRANT_SCOPE
            or not azure_sync.DIGEST.fullmatch(manifest["grant_sha256"])
            or {hashlib.sha256(x.encode()).hexdigest() for x in manifest["roots"]} != drive_sync.APPROVED_ROOT_HASHES):
        raise ValueError("Unexpected private archive policy or roots")
    result = {}
    for file in manifest["files"]:
        ident, sha, kind = file["drive_file_id"], file["source_sha256"], file["mime_type"]
        path = PurePosixPath(file["path"])
        if (ident in result or not drive_sync.ID.fullmatch(ident) or file["folder_id"] not in manifest["roots"]
                or kind not in MEDIA or file["container"] != MEDIA[kind]
                or not azure_sync.DIGEST.fullmatch(sha) or not str(file["version"]).isdecimal()
                or file["blob_name"] != financial_archive.PREFIX + "objects/" + sha
                or path.is_absolute() or ".." in path.parts or not path.name
                or any(ord(c) < 32 or c == "\\" for c in file["path"])
                or type(file["size"]) is not int or file["size"] <= 0):
            raise ValueError("Unexpected original file entry")
        result[ident] = {k:file[k] for k in ("drive_file_id","path","version","mime_type","size","source_sha256")}
    if not result:
        raise ValueError("Empty private archive manifest")
    return result


def activate_manifest(manifest_bytes, expected_sha):
    """Called by the publisher after complete Blob readback; do not activate a partial archive."""
    from scripts.team_finance_coverage import db_login

    count = len(entries(manifest_bytes, expected_sha))
    with db_login("WRITE") as db:
        db.execute("SET LOCAL ROLE bizmath_ingest")
        db.execute("SELECT pg_advisory_xact_lock(1642683559)")
        cur = db.execute("SELECT sha256 FROM bizmath_team_drive.archive_current WHERE singleton").fetchone()
        if cur and cur[0] == expected_sha:
            return {"status":"NO_CHANGE", "files":count, "manifest_sha256":expected_sha}
        inserted = db.execute("""INSERT INTO bizmath_team_drive.archive_catalog(sha256,manifest) VALUES (%s,%s)
                ON CONFLICT DO NOTHING RETURNING sha256""", (expected_sha, manifest_bytes)).fetchone()
        if not inserted:
            raise ValueError("A superseded archive cannot replace the current edition")
        db.execute("""INSERT INTO bizmath_team_drive.archive_current VALUES (true,%s)
            ON CONFLICT (singleton) DO UPDATE SET sha256=excluded.sha256""", (expected_sha,))
    return {"status":"UPDATED", "files":count, "manifest_sha256":expected_sha}


def install_routes(app, team):
    from .team_cloud_metadata import connection

    @lru_cache(maxsize=2)
    def manifest(sha):
        with connection() as db:
            row = db.execute("SELECT manifest FROM bizmath_team_drive.published_archive WHERE sha256=%s",(sha,)).fetchone()
        if not row:
            raise HTTPException(409, "Ấn bản kho báo cáo đã thay đổi.")
        return entries(bytes(row[0]),sha)

    def published(request):
        if not team.authorized(request):
            raise HTTPException(401, "Cần đăng nhập tài khoản nhóm.")
        with connection() as db:
            row = db.execute("SELECT sha256 FROM bizmath_team_drive.published_archive").fetchone()
        return (row[0], manifest(row[0])) if row else (None, {})

    @app.get("/api/v1/team/drive-originals")
    def originals(request: Request, kind: str | None = Query(None, pattern="^(pdf|ocr)$"),
                  search: str = Query("", max_length=150), limit: int = Query(50, ge=1, le=200),
                  offset: int = Query(0, ge=0)):
        sha, files = published(request)
        mime = {"pdf":"application/pdf","ocr":"text/markdown"}.get(kind)
        matched = sorted((f for f in files.values() if (not mime or f["mime_type"] == mime)
                        and search.casefold() in f["path"].casefold()), key=lambda f:(f["path"],f["drive_file_id"]))
        return {"manifest_sha256":sha,"total":len(matched),"offset":offset,"limit":limit,
                "items":matched[offset:offset+limit]}

    @app.get("/api/v1/team/drive-originals/{edition}/{ident}")
    def download(request: Request, edition: str, ident: str):
        sha, files = published(request)
        if sha != edition or ident not in files:
            raise HTTPException(404,"Không tìm thấy bản gốc trong ấn bản hiện hành.")
        from azure.core import MatchConditions
        from azure.core.exceptions import AzureError
        from src.data_collection import azure_sync, financial_archive
        from src.ingestion.drive_original_archive import MEDIA

        item = files[ident]
        checksum, size = item["source_sha256"], item["size"]
        stream = SpooledTemporaryFile(max_size=1024*1024, mode="w+b")
        try:
            with closing(azure_sync.connect((MEDIA[item["mime_type"]],))) as service:
                blob = financial_archive._client(service,MEDIA[item["mime_type"]],checksum)
                props = financial_archive._properties(blob,checksum,size)
                check = hashlib.sha256()
                for chunk in blob.download_blob(etag=props.etag,match_condition=MatchConditions.IfNotModified).chunks():
                    if stream.tell() + len(chunk) > size:
                        raise ValueError("Unexpected object size")
                    stream.write(chunk)
                    check.update(chunk)
            if stream.tell() != size or check.hexdigest() != checksum:
                raise ValueError("Object readback differs from the released original")
            if not team.authorized(request):
                raise HTTPException(401,"Phiên đăng nhập đã hết hạn.")
            stream.seek(0)
        except (AzureError, ValueError):
            stream.close()
            raise HTTPException(503,"Chưa thể xác minh bản gốc trên Azure Blob.") from None
        except BaseException:
            stream.close()
            raise
        filename = quote(PurePosixPath(item["path"]).name, safe="")
        return StreamingResponse(iter(lambda:stream.read(65536), b""),
                media_type="application/pdf" if item["mime_type"] == "application/pdf" else "text/plain; charset=utf-8",
                headers={"Content-Disposition":"attachment; filename*=UTF-8''" + filename,
                         "Content-Length":str(size),"X-Bizmath-SHA256":checksum},
                background=BackgroundTask(stream.close))

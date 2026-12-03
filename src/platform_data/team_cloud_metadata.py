"""Read approved private Azure datasets through authenticated research routes."""
import os
from contextlib import contextmanager

from fastapi import HTTPException, Query, Request


@contextmanager
def connection():
    import psycopg
    from .postgres import checked_dsn

    dsn = os.environ.get("BIZMATH_POSTGRES_TEAM_METADATA_DSN")
    if not dsn:
        raise HTTPException(503, "Chưa cấu hình kết nối danh mục nội bộ.")
    try:
        with psycopg.connect(checked_dsn(dsn)) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL ROLE bizmath_team_metadata_reader")
            db.execute("SET LOCAL statement_timeout='4s'")
            yield db
    except (psycopg.Error, ValueError):
        raise HTTPException(503, "Không truy cập được danh mục nội bộ.") from None


def drive_page(db, limit, offset):
    row = db.execute("""SELECT snapshot, cardinality(items) FROM bizmath_team_drive.edition
        ORDER BY published_at DESC,snapshot DESC LIMIT 1""").fetchone()
    if not row:
        return {"items": [], "total": 0, "offset": offset, "limit": limit}
    items = db.execute("""SELECT v.item FROM bizmath_team_drive.edition e
        CROSS JOIN LATERAL unnest(e.items[%s:%s]) WITH ORDINALITY AS x(id,n)
        JOIN bizmath_team_drive.item_version v ON v.digest=x.id
        WHERE e.snapshot=%s ORDER BY x.n""", (offset + 1, offset + limit, row[0]))
    return {"items": [r[0] for r in items], "total": row[1], "offset": offset,
            "limit": limit, "manifest_sha256": row[0]}


def install_routes(app, team):
    def read(request, query, limit, offset):
        if not team.authorized(request):
            raise HTTPException(401, "Cần đăng nhập tài khoản nhóm.")
        with connection() as db:
            result = query(db, limit, offset)
        if not team.authorized(request):
            raise HTTPException(401, "Phiên đăng nhập đã hết hạn.")
        return result

    @app.get("/api/v1/team/drive-catalog")
    def drive(request: Request, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=10000000)):
        return read(request, drive_page, limit, offset)

    @app.get("/api/v1/team/sbv-series")
    def sbv_series(request: Request, limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0)):
        def series(db, limit, offset):
            sql = " FROM bizmath_team_research.sbv_observations"
            total = db.execute("SELECT count(DISTINCT code)" + sql).fetchone()[0]
            # Read a single JSON document for each selected series. The JSON includes provenance
            # and is much larger than the indexed code and period.
            rows = db.execute("""WITH groups AS MATERIALIZED (
                    SELECT code,min(period) AS sample,count(*) AS n FROM bizmath_team_research.sbv_observations
                    GROUP BY code ORDER BY code LIMIT %s OFFSET %s)
                SELECT g.code, (SELECT s.payload->>'dataset_id' FROM bizmath_team_research.sbv_observations s
                    WHERE s.code=g.code AND s.period=g.sample LIMIT 1), g.n
                FROM groups g ORDER BY g.code""", (limit, offset))
            return {"items":[{"code":r[0], "dataset_id":r[1], "observations":r[2]} for r in rows],
                    "total":total, "limit":limit, "offset":offset}
        return read(request, series, limit, offset)

    @app.get("/api/v1/team/sbv-observations")
    def sbv(request: Request, code: str | None = Query(None, max_length=140),
            start: str | None = Query(None, max_length=10), end: str | None = Query(None, max_length=10),
            limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=10000000)):
        if start and end and start > end:
            raise HTTPException(422, "Kỳ đầu phải trước hoặc bằng kỳ cuối.")

        def observations(db, limit, offset):
            conditions, params = [], []
            for clause, value in (("code=%s", code), ("period>=%s", start), ("period<=%s", end)):
                if value:
                    conditions.append(clause)
                    params.append(value)
            base = " FROM bizmath_team_research.sbv_observations"
            if conditions:
                base += " WHERE " + " AND ".join(conditions)
            total = db.execute("SELECT count(*)" + base, params).fetchone()[0]
            records = db.execute("SELECT payload" + base + " ORDER BY period DESC,code,ordinal LIMIT %s OFFSET %s",
                                 [*params, limit, offset])
            return {"items":[r[0] for r in records], "total":total, "limit":limit, "offset":offset}
        return read(request, observations, limit, offset)

    @app.get("/api/v1/team/finance-coverage")
    def finance(request: Request, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=10000000)):
        from .team_finance_cloud import coverage_page
        return read(request, coverage_page, limit, offset)


def initialize():
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict
    from .postgres import checked_dsn

    reader = checked_dsn(os.environ["BIZMATH_POSTGRES_TEAM_METADATA_DSN"])
    admin = checked_dsn(os.environ["BIZMATH_POSTGRES_ADMIN_DSN"])
    secret = conninfo_to_dict(reader)
    if secret["user"] != "bizmath_team_catalog_web" or any(
            secret.get(k) != conninfo_to_dict(admin).get(k) for k in ("host","port","dbname")):
        raise ValueError("Configure the dedicated metadata login on the same server")
    with psycopg.connect(admin) as db:
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='bizmath_team_catalog_web'").fetchone():
            verifier = db.pgconn.encrypt_password(secret["password"].encode(), secret["user"].encode(), b"scram-sha-256")
            db.execute(sql.SQL("CREATE ROLE bizmath_team_catalog_web LOGIN PASSWORD {}").format(sql.Literal(verifier.decode())))
        db.execute("GRANT bizmath_team_metadata_reader TO bizmath_team_catalog_web")
        if db.execute("""SELECT pg_has_role('bizmath_web','bizmath_team_metadata_reader','MEMBER')
            OR pg_has_role('bizmath_team_catalog_web','bizmath_ingest','MEMBER')
            OR pg_has_role('bizmath_api','bizmath_team_metadata_reader','MEMBER')""").fetchone()[0]:
            raise ValueError("Unexpected metadata role membership")
    with connection() as db:
        db.execute("SELECT 1")
    print("Private metadata login authenticated.")


if __name__ == "__main__":
    initialize()

"""Read the current team-generated coverage edition through a private reader."""
from psycopg.rows import dict_row


def coverage_page(db, limit, offset):
    if not 1 <= limit <= 200 or offset < 0:
        raise ValueError("Invalid coverage page")
    with db.cursor(row_factory=dict_row) as cursor:
        edition = cursor.execute("""
            SELECT manifest_sha, manifest FROM bizmath_team_finance.editions
            ORDER BY loaded_at DESC, manifest_sha LIMIT 1
        """).fetchone()
        if not edition:
            return {"items": [], "total": 0, "limit": limit, "offset": offset, "manifest_sha256": None}
        slices = edition["manifest"]["objects"]
        items = cursor.execute("""
            SELECT s.resource, c.symbol, c.period, c.scope, c.available, c.missing
            FROM bizmath_team_finance.coverage c JOIN bizmath_team_finance.slices s USING(digest)
            WHERE c.digest = ANY(%s) ORDER BY s.resource, c.symbol, c.period, c.scope
            LIMIT %s OFFSET %s
        """, ([s["sha256"] for s in slices], limit, offset)).fetchall()
        return {"items": items, "total": sum(s["rows"] for s in slices), "limit": limit,
                "offset": offset, "manifest_sha256": edition["manifest_sha"]}

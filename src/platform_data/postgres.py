"""Bounded, read-only PostgreSQL adapter for the public release API."""
import ipaddress
import re
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import RowMaker
from psycopg_pool import ConnectionPool, PoolTimeout

from .etl import canonical

SCHEMA = "bizmath"
# translate maps đ to d and removes combining accents after NFD decomposition.
FOLD_CHARACTERS = "đĐ" + "".join(chr(i) for i in range(0x0300, 0x0370))
LOCK = 1642683517
JSON_FIELDS = {"inputs_json", "changed_resources", "metadata", "members_json", "sources_json", "rights_evidence"}


def local_endpoint(dsn):
    """Return true only for a Unix socket or an explicit single loopback endpoint."""
    params = conninfo_to_dict(dsn)
    host = params.get("host", "")
    if not host or any(k in params for k in ("service", "hostaddr")) or "," in host:
        return False
    if host.startswith("/") or host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def checked_dsn(dsn):
    params = conninfo_to_dict(dsn)
    if not params.get("dbname") or not params.get("host") or any(k in params for k in ("service", "hostaddr", "options")):
        raise ValueError("Provide an explicit PostgreSQL host and database in the DSN")
    if not local_endpoint(dsn) and params.get("sslmode") != "verify-full":
        raise ValueError("Remote PostgreSQL connections require sslmode=verify-full")
    return dsn


class PostgresUnavailable(Exception):
    """Database or service role unavailable."""


def wire_value(name, value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if name in JSON_FIELDS and not isinstance(value, str):
        return canonical(value)
    return value


class ApiRow(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def api_rows(cursor) -> RowMaker:
    names = [col.name for col in cursor.description] if cursor.description else []
    return lambda values: ApiRow((k, wire_value(k, v)) for k, v in zip(names, values))


class QuerySession:
    def __init__(self, db):
        self.db = db

    def execute(self, query, parameters=()):
        if query == "PRAGMA user_version":
            return self.db.execute("SELECT max(version) FROM schema_migrations")
        if query.upper() == "BEGIN":
            return None  # The pool checkout already holds a repeatable-read transaction.
        if query == "SELECT COUNT(*) FROM revisions":
            query = "SELECT total FROM revision_count"
        query = query.replace("json_extract(metadata,'$.exchange')", "(metadata->>'exchange')")
        query = re.sub(r"instr\(lower\((\w+)\),lower\(\?\)\)", r"strpos(lower(\1),lower(?))", query)
        # Core PostgreSQL functions suffice on the existing UTF-8 server.
        query = re.sub(r"instr\(vi_fold\((\w+)\),\?\)",
                       rf"strpos(lower(translate(normalize(\1, NFD), '{FOLD_CHARACTERS}', 'dd')),?)", query)
        query = query.replace("FROM observations)", "FROM observations) AS period_list")
        query = re.sub(r"(ORDER BY publication_date DESC)(?! NULLS)", r"\1 NULLS LAST", query)
        return self.db.execute(query.replace("?", "%s"), parameters)


class PostgresReader:
    def __init__(self, dsn, *, team=False):
        self.team = team
        self.pool = ConnectionPool(checked_dsn(dsn), min_size=0, max_size=4, timeout=5,
                                   kwargs={"connect_timeout": 4, "row_factory": api_rows}, open=True)

    @contextmanager
    def connection(self):
        try:
            with self.pool.connection() as db, db.transaction():
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                if self.team:
                    db.execute("SET LOCAL ROLE bizmath_team_metadata_reader")
                    db.execute("SET LOCAL search_path = pg_catalog,bizmath_team_finance")
                    db.execute("SET LOCAL statement_timeout='12s'")
                else:
                    db.execute("SET LOCAL ROLE bizmath_api")
                    db.execute("SET LOCAL search_path = pg_catalog,bizmath")
                db.execute("SET LOCAL TIME ZONE 'UTC'")
                yield QuerySession(db)
        except (PoolTimeout, psycopg.OperationalError, psycopg.errors.InsufficientPrivilege,
                psycopg.errors.UndefinedTable, psycopg.errors.InvalidParameterValue) as exc:
            raise PostgresUnavailable("PostgreSQL release database unavailable") from exc

    def close(self):
        self.pool.close()

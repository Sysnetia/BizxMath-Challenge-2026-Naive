"""Create dedicated database logins from protected process configuration."""
import os

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from .postgres import checked_dsn
from .postgres_sync import grant,migrate


def main():
    admin = checked_dsn(os.environ["BIZMATH_POSTGRES_ADMIN_DSN"])
    base = conninfo_to_dict(admin)
    users = []
    for purpose in ("READ","WRITE"):
        dsn = checked_dsn(os.environ["BIZMATH_POSTGRES_"+purpose+"_DSN"])
        parts = conninfo_to_dict(dsn)
        if any(base.get(k) != parts.get(k) for k in ("host","port","dbname")):
            raise ValueError("Role DSNs must point to the same database")
        users.append((parts["user"],parts["password"],dsn))
    if len({base["user"],users[0][0],users[1][0]}) != 3:
        raise ValueError("Provide three distinct database logins")
    migrate(admin)
    with psycopg.connect(admin) as db:
        for user,pw,_ in users:
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s",(user,)).fetchone():
                # Only the SCRAM verifier reaches PostgreSQL statement logs.
                verifier = db.pgconn.encrypt_password(pw.encode(),user.encode(),b"scram-sha-256").decode()
                db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(user),sql.Literal(verifier)))
    for _,_,dsn in users:
        with psycopg.connect(dsn) as db:
            db.execute("SELECT 1")
    grant(admin,users[0][0],users[1][0])
    print("Reader and writer authenticated with separate restricted roles.")


if __name__ == "__main__":
    main()


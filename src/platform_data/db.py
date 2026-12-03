import sqlite3
import unicodedata
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).with_name("migrations")

def search_key(value):
    """Compare Vietnamese text without case, tone marks or the stroke in đ."""
    value = (value or "").lower().replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFD", value) if not unicodedata.combining(c))


@contextmanager
def connection(path, *, readonly=False):
    path = Path(path).resolve()
    if not readonly:
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path.as_uri() + ("?mode=ro" if readonly else "?mode=rwc"), uri=True, timeout=20)
    db.row_factory = sqlite3.Row
    db.create_function("vi_fold", 1, search_key, deterministic=True)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        if not readonly:
            db.execute("PRAGMA journal_mode=WAL")
        yield db
    finally:
        db.close()

def migrate(path):
    with connection(path) as db:
        for script in sorted(MIGRATIONS.glob("*.sql")):
            version = int(script.stem)
            db.execute("BEGIN IMMEDIATE")
            try:
                current = db.execute("PRAGMA user_version").fetchone()[0]
                if current < version:
                    if current + 1 != version:
                        raise ValueError("Missing database migration")
                    statement = ""
                    for line in script.read_text(encoding="utf8").splitlines():
                        statement += line + "\n"
                        if sqlite3.complete_statement(statement):
                            db.execute(statement)
                            statement = ""
                    if statement.strip():
                        raise ValueError("Incomplete SQL migration")
                    db.execute(f"PRAGMA user_version={version}")
                db.commit()
            except Exception:
                db.rollback()
                raise

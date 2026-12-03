import argparse
import json
import os
from pathlib import Path
from .db import connection, migrate
from .etl import sync

def main():
    parser=argparse.ArgumentParser(description="BIZMATH local release database and API")
    parser.add_argument("command",choices=["init","sync","status","serve","backup"])
    parser.add_argument("--data-dir",type=Path,default=Path("data"))
    parser.add_argument("--db",type=Path,default=os.getenv("BIZMATH_DATABASE_PATH"))
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--dest",type=Path)
    a=parser.parse_args()
    db=a.db or a.data_dir/"raw/platform/bizmath.sqlite3"
    if a.command=="init":
        migrate(db)
    elif a.command=="sync":
        print(json.dumps(sync(a.data_dir,db),ensure_ascii=True))
    elif a.command=="serve":
        import uvicorn
        from .api import create_app
        uvicorn.run(create_app(db),host="127.0.0.1",port=a.port)
    else:
        with connection(db,readonly=True) as session:
            if a.command=="backup":
                if not a.dest or a.dest.exists():
                    parser.error("Backup requires a new destination file")
                with connection(a.dest) as target:
                    session.backup(target)
                    if target.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                        raise ValueError("Backup integrity check failed")
            else:
                print(json.dumps({"schema":session.execute("PRAGMA user_version").fetchone()[0],
                    "integrity":session.execute("PRAGMA integrity_check").fetchone()[0],
                    "rows":{t:session.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in
                    ("observations","banks","reports","financial_facts","benchmarks","releases","revisions")}}))
if __name__=="__main__":
    main()

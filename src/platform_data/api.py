"""Local application API. Reads published rows and releases only."""
import asyncio
import hashlib
import hmac
import json
import os
import sqlite3
from pathlib import Path
from contextlib import ExitStack, asynccontextmanager, contextmanager
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .db import connection, search_key
from .presentation_metadata import evidence_for_release, publication_metadata

ROOT = Path(__file__).resolve().parents[2]
FINANCE = {"prices", "quotes", "financials", "ratios", "valuations", "actions", "shares", "valuation-windows"}
RESOURCES = ("banks","indicators","observations","industry","benchmarks","screener","compare","reports","source-health","freshness","financial-quality","periods",*sorted(FINANCE))

class Page(BaseModel):
    items: list[dict]
    total: int
    limit: int
    offset: int

class Release(BaseModel):
    seq: int
    release_id: str
    created_at: str
    changed_rows: int
    changed_resources: list[str]

def latest(db, history='releases'):
    row = db.execute("SELECT seq,release_id,created_at,changed_rows,changed_resources FROM "+history+" ORDER BY seq DESC LIMIT 1").fetchone()
    if row is None:
        raise HTTPException(503,"No validated release has been loaded")
    v = dict(row)
    v["changed_resources"] = json.loads(v["changed_resources"])
    return v

def render(row):
    r=dict(row)
    if "metadata" in r:
        extra=json.loads(r.pop("metadata"))
        r.update({k:extra.get(k) or None for k in ("security_id","isin","exchange","short_name","name_en","first_trading_date","website","ir_url","subindustry","verified_on")})
    if "members_json" in r:
        r["members"]=json.loads(r.pop("members_json"))
    if "raw_sha256" in r:
        r["source_urls"]=(r["source_url"] or "").split()
        r["source_url"]=next(iter(r["source_urls"]),None)
        r.pop("record_sha",None)
    for field, key in (("sources_json","sources"),("inputs_json","inputs")):
        if field in r:
            r[key] = json.loads(r.pop(field))
    return r

def create_app(db_path, frontend=None, *, mode="public", data_dir=None, team=None, postgres_dsn=None, team_postgres_dsn=None):
    if mode not in {"public","research"}:
        raise ValueError("Choose public or research mode")
    private = mode == "research"
    if private and (team is None or (not postgres_dsn and not data_dir)):
        raise ValueError("Research mode requires team authentication and a configured backend")
    if bool(team_postgres_dsn) != bool(private and postgres_dsn):
        raise ValueError("Cloud research requires separate public and team reader connections")
    private_reader = None
    reader = None
    if postgres_dsn:
        from .postgres import PostgresReader, PostgresUnavailable
        reader = PostgresReader(postgres_dsn)
        if private:
            private_reader = PostgresReader(team_postgres_dsn, team=True)

    def research_db(db):
        return db.team_session() if private_reader else db

    def may_read(db, resource):
        if private_reader:
            # Only the authenticated Research app has the private reader. Its SQL views
            # select the verified active edition and contain only authorized resources.
            return resource in FINANCE | {"financial-quality","benchmarks","screener","compare","reports"}
        from .research import can_read
        return can_read(db, data_dir, resource)

    def head(db):
        public = latest(db)
        if not private:
            return public
        internal = latest(research_db(db), "research_runs" if private_reader else "team.research_runs")
        return {"seq":public["seq"]+internal["seq"],
                "release_id":hashlib.sha256((public["release_id"]+internal["release_id"]).encode()).hexdigest(),
                "created_at":max(public["created_at"],internal["created_at"]),
                "changed_rows":public["changed_rows"]+internal["changed_rows"],
                "changed_resources":[]}

    @contextmanager
    def read():
        if reader is not None:
            with reader.connection() as db, ExitStack() as stack:
                if private_reader:
                    team_session = None

                    def current_team_session():
                        nonlocal team_session
                        if team_session is None:
                            team_session = stack.enter_context(private_reader.connection())
                        return team_session

                    db.team_session = current_team_session
                yield db
            return
        with connection(path,readonly=True) as db:
            # Check database identity on every open, including after a file replacement.
            marked = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_runs'").fetchone()
            if marked:
                raise HTTPException(503,"Database audience mismatch")
            if db.execute("SELECT 1 FROM banks WHERE name IS NOT NULL OR source_url IS NOT NULL OR EXISTS "
                          "(SELECT 1 FROM json_each(banks.metadata) WHERE key <> 'subindustry') LIMIT 1").fetchone():
                raise HTTPException(503,"Use a release verified against the distributable bank roster")
            if private:
                from .research import DB_NAME, can_read as research_access
                research = (Path(data_dir)/"raw/platform"/DB_NAME).resolve()
                db.execute("ATTACH DATABASE ? AS team",(research.as_uri()+"?mode=ro",))
                if not team.edition_allowed(data_dir) or not research_access(db,data_dir):
                    raise HTTPException(403,"The internal display receipt has changed")
            yield db
            if private and (not team.edition_allowed(data_dir) or not research_access(db,data_dir)):
                raise HTTPException(403,"The internal display receipt changed during this request")

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            if private_reader is not None:
                private_reader.close()
            if reader is not None:
                reader.close()
    path = Path(db_path)
    assets = Path(frontend or ROOT / "frontend")
    app = FastAPI(title="BIZMATH data API",version="7.0",lifespan=lifespan)
    if private:
        team.install(app)
        from .team_cloud_metadata import install_routes
        install_routes(app, team)
        if private_reader:
            from .team_drive_content import install_routes as install_originals
            install_originals(app, team)
    base="/api/v1"

    @app.exception_handler(sqlite3.OperationalError)
    async def unavailable_database(request, exc):
        return JSONResponse({"detail":"Release database unavailable. Check the local sync and database path."}, status_code=503)
    if reader is not None:
        app.add_exception_handler(PostgresUnavailable, unavailable_database)

    @app.get("/instance",include_in_schema=False)
    def instance():
        return {"id":getattr(app.state,"instance",None)}

    @app.get("/ready",include_in_schema=False)
    def readiness():
        with read() as db:
            current=head(db)
            schema=db.execute("PRAGMA user_version").fetchone()[0]
            if not schema or not db.execute("SELECT 1 FROM observations LIMIT 1").fetchone():
                raise HTTPException(503,"Release not loaded")
            return {"status":"ready","database":"postgresql" if reader else "sqlite_snapshot","schema":schema,
                    **({} if private else {"release_id":current["release_id"],"snapshot_created_at":current["created_at"]})}

    postgres_dictionary = None

    @app.get(base + "/indicator-dictionary", response_model=Page)
    def indicator_dictionary(response: Response, indicator_id: str | None = Query(None, max_length=250),
                             indicator_code: str | None = Query(None, max_length=120),
                             resource: str | None = Query(None, max_length=50),
                             definition_id: str | None = Query(None, max_length=150),
                             method: str | None = Query(None, max_length=80),
                             search: str | None = Query(None, max_length=150),
                             limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
        """Tra cứu chỉ tiêu, định nghĩa và công thức theo phiên bản phương pháp."""
        from .indicator_dictionary import edition_sha256, lookup, read_postgres_edition
        nonlocal postgres_dictionary
        if reader is not None and postgres_dictionary is None:
            with read() as db:
                try:
                    postgres_dictionary = read_postgres_edition(db)
                except ValueError as exc:
                    raise HTTPException(503, "Không thể xác minh từ điển trên PostgreSQL") from exc
        response.headers["X-Bizmath-Dictionary-SHA256"] = edition_sha256()
        response.headers["X-Bizmath-Dictionary-Storage"] = "postgresql" if postgres_dictionary is not None else "release-file"
        return lookup(records=postgres_dictionary, indicator_id=indicator_id, indicator_code=indicator_code, resource=resource,
                      definition_id=definition_id, method=method, search=search, limit=limit, offset=offset)

    @app.get(base+"/health")
    def health():
        with read() as db:
            r=head(db)
            return {"status":"ok","audience":"authenticated_team" if private else "public","storage":"postgresql" if reader else "sqlite_snapshot","snapshot_created_at":r["created_at"],"release_id":r["release_id"],"schema_version":db.execute("PRAGMA user_version").fetchone()[0]}
    @app.get(base+"/release",response_model=Release)
    def release():
        with read() as db:
            return head(db)
    @app.get(base+"/ops/status")
    def ops(authorization: Annotated[str|None,Header()] = None):
        token=os.getenv("BIZMATH_OPS_TOKEN")
        if not token or not hmac.compare_digest((authorization or "").encode(),("Bearer "+token).encode()):
            raise HTTPException(403,"Operations access requires authorization")
        with read() as db:
            return {"release":head(db),"revisions":db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0]}
    @app.get(base+"/events")
    async def events(request: Request,last_event_id: Annotated[int|None,Header(ge=0)] = None):
        async def stream():
            with read() as db:
                initial = head(db)["seq"]
            # Send the current release on initial connect so changes between HTTP bootstrap and SSE cannot be missed.
            seq = initial - 1 if last_event_id is None or last_event_id > initial else last_event_id
            yield ": connected\n\n"
            while not await request.is_disconnected():
                if private and not team.authorized(request):
                    return
                with read() as db:
                    if private:
                        combined=head(db)
                        batch=[{**combined,"changed_resources":"[]"}] if seq!=combined["seq"] else []
                    else:
                        batch=db.execute("SELECT seq,release_id,changed_resources FROM releases WHERE seq>? ORDER BY seq LIMIT 50",(seq,)).fetchall()
                for r in batch:
                    seq=r["seq"]
                    msg=json.dumps({"release_id":r["release_id"],"changed_resources":json.loads(r["changed_resources"])})
                    yield f"id: {seq}\nevent: release\ndata: {msg}\n\n"
                if not batch:
                    yield ": heartbeat\n\n"
                await asyncio.sleep(5)
        return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})
    @app.get(base+"/banks/{symbol}")
    def bank(symbol: str):
        with read() as db:
            r=db.execute("SELECT * FROM banks WHERE symbol=?",(symbol.upper(),)).fetchone()
            if not r:
                raise HTTPException(404,"Unknown bank")
            return render(r)
    def document_index(db):
        directory=(Path(data_dir or ROOT/"data")/"raw/reports/objects").resolve()
        from .etl import rows
        catalog=ROOT/"data/metadata/document_catalog.csv"
        digest=json.loads(db.execute("SELECT inputs_json FROM releases ORDER BY seq DESC LIMIT 1").fetchone()[0]).get("metadata/document_catalog.csv")
        content=catalog.read_bytes()
        if hashlib.sha256(content).hexdigest()!=digest:
            return {}
        catalog_rows=list(rows(content))
        approved={}
        if directory.is_dir() and (ROOT/"data/metadata/report_sources.json").is_file():
            from collections import Counter
            try:
                from src.data_collection.azure_sync import cleared_document_editions
                approved=cleared_document_editions(catalog_rows,Counter())
            except ModuleNotFoundError:
                # The portable public runtime can show the catalog without archive tooling.
                pass
        result={}
        for row in catalog_rows:
            edition=(row["document_id"],row["version"])
            sha=approved.get(edition)
            path=None
            if sha:
                candidate=directory/(sha+".pdf")
                if candidate.resolve()==candidate and candidate.is_file():
                    path=candidate
            result[edition]=(path,row)
        return result

    @app.get(base+"/documents/{document_id}/{version}/pdf")
    def pdf(document_id:str,version:str,preview:bool=False):
        with read() as db:
            entry=document_index(db).get((document_id,version))
            if entry is None or entry[0] is None:
                raise HTTPException(404,"This edition has no approved local copy")
            path,row=entry
            raw=path.read_bytes()
            if (len(raw)!=int(row["file_size"]) or not raw.startswith(b"%PDF-")
                    or hashlib.sha256(raw).hexdigest()!=row["sha256"]):
                raise HTTPException(503,"Document checksum failed")
            disposition="inline" if preview else "attachment"
            return Response(raw,media_type="application/pdf",headers={"Cache-Control":"no-store",
                            "Content-Disposition":disposition+"; filename="+row["sha256"]+".pdf",
                            "Content-Security-Policy":"frame-ancestors 'none'",
                            "X-Content-Type-Options":"nosniff"})

    @app.get(base+"/financial-series")
    def financial_series(symbol: str=Query(...,max_length=10), resource: str=Query(...,max_length=30)):
        if resource not in FINANCE:
            raise HTTPException(422,"Unknown financial dataset")
        with read() as db:
            if private:
                if not may_read(db,resource):
                    raise HTTPException(403,"Dataset outside team grant")
                db=research_db(db)
                table="research_facts"
            else:
                from .financial_release import can_read
                if not can_read(db):
                    return JSONResponse({"items":[]},headers={"Cache-Control":"no-store"})
                table="financial_facts"
            rr=db.execute("SELECT code,scope,unit,definition_version,MIN(period) AS first_period, MAX(period) AS latest_period,"
                          "COUNT(*) AS observations FROM "+table+" WHERE symbol=? AND resource=? "
                          "GROUP BY code,scope,unit,definition_version ORDER BY code,scope,definition_version",(symbol.upper(),resource))
            return JSONResponse({"items":[dict(r) for r in rr]},headers={"Cache-Control":"no-store"})

    def route(resource):
        def page(request: Request, code: str|None=Query(None,max_length=120), symbol: str|None=Query(None,max_length=10),
                 symbols: str|None=Query(None,max_length=160), scope: str|None=Query(None,max_length=50),
                 layer: str|None=Query(None,pattern="^(mvp|supporting)$"), frequency: str|None=Query(None,max_length=12),
                 start: str|None=Query(None,max_length=10), end: str|None=Query(None,max_length=10),
                 metric: str|None=Query(None,max_length=100), search: str|None=Query(None,max_length=150),
                 publisher: str|None=Query(None,max_length=100), report_type: str|None=Query(None,max_length=100),
                 definition_version: str|None=Query(None,max_length=150), exchange: str|None=Query(None,max_length=10), limit: int=Query(50,ge=1,le=500), offset: int=Query(0,ge=0)):
            if start and end and start>end:
                raise HTTPException(422,"Start exceeds end")
            filters=[]
            parameters=[]
            def eq(col, val):
                if val:
                    filters.append(col+"=?")
                    parameters.append(val)
            def bounds(col):
                for sign,val in ((">=",start),("<=",end)):
                    if val:
                        filters.append(col+sign+"?")
                        parameters.append(val)
            def symbol_list():
                eq("symbol",symbol.upper() if symbol else None)
                if symbols:
                    values=list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))
                    if not 1<=len(values)<=27:
                        raise HTTPException(422,"Select 1 to 27 symbols")
                    filters.append("symbol IN ("+",".join("?" for s in values)+")")
                    parameters.extend(values)
            if resource in {"observations","industry"}:
                table=resource
                order="period DESC,code"
                for k,v in (("code",code),("scope",scope),("layer",layer),("frequency",frequency)): eq(k,v)
                bounds("period")
            elif resource=="periods":
                table="(SELECT DISTINCT code, frequency, period FROM observations)"
                order="period DESC,code"
                eq("code",code)
                eq("frequency",frequency)
                bounds("period")
            elif resource=="financial-quality":
                table="financial_quality"
                order="period DESC,symbol,resource,code,scope"
                symbol_list()
                eq("code",code)
                eq("scope",scope)
                bounds("period")
            elif resource in {"banks","indicators","freshness","source-health","reports","benchmarks"}:
                table={"source-health":"source_health","freshness":"indicators"}.get(resource,resource)
                order={"banks":"symbol","indicators":"code","source_health":"source_id","reports":"publication_date DESC,document_id,version","benchmarks":"period DESC,code,scope,method"}[table]
                if table=="banks":
                    symbol_list()
                    eq("json_extract(metadata,'$.exchange')",exchange)
                if table=="indicators":
                    eq("code",code)
                    eq("frequency",frequency)
                if table=="reports":
                    eq("report_type",report_type)
                    eq("publisher",publisher)
                    bounds("reference_period")
                    symbol_list()
                if table=="benchmarks":
                    eq("code",code)
                    eq("scope",scope)
                    bounds("period")
            else:
                table="screener" if resource in {"screener","compare"} else "financial_facts"
                order="period DESC,symbol,resource,code,scope,definition_version"
                if resource in FINANCE: eq("resource",resource)
                symbol_list()
                eq("code", code or metric)
                eq("scope",scope)
                bounds("period")
            if resource in FINANCE or resource in {"compare","screener"}:
                eq("definition_version",definition_version)
            if search and search.strip():
                cols={"banks":["symbol","name"],"indicators":["code","name"],"reports":["title","publisher","report_type"],"source_health":["source_id","provider"]}.get(table,["code"])
                filters.append("("+ " OR ".join("instr(vi_fold("+c+"),?)>0" for c in cols)+")")
                parameters.extend([search_key(search.strip())]*len(cols))
            with read() as db:
                db.execute("BEGIN")
                rel=head(db)
                financial = table in {"financial_facts","financial_quality","screener","benchmarks"}
                result_db=db
                if private and (financial or table=="reports"):
                    if may_read(db,resource):
                        result_db=research_db(db)
                        table={"financial_facts":"research_facts","financial_quality":"research_quality",
                               "screener":"research_screener","benchmarks":"research_benchmarks",
                               "reports":("research_report_library" if private_reader else "(SELECT * FROM report_library WHERE symbol IS NULL UNION ALL SELECT * FROM research_reports) AS combined_reports")}[table]
                    elif financial:
                        raise HTTPException(403,"This resource is outside the team display grant")
                    else:
                        table="report_library"
                        filters.append("symbol IS NULL")
                elif financial or table=="reports":
                    from .financial_release import can_read
                    if table=="reports":
                        table="report_library"
                        if not can_read(db):
                            filters.append("symbol IS NULL")
                    elif not can_read(db):
                        return JSONResponse({"items":[],"total":0,"limit":limit,"offset":offset},
                                            headers={"Cache-Control":"no-store"})
                where = (" WHERE "+" AND ".join(filters)) if filters else ""
                tag='"'+hashlib.sha256((rel["release_id"]+str(request.url.path)+"?"+str(request.url.query)).encode()).hexdigest()+'"'
                headers={"ETag":tag,"Cache-Control":"no-store" if financial else "no-cache"}
                if resource=="reports": headers["Cache-Control"]="no-store"
                if not private and resource not in {"reports","freshness"} and request.headers.get("if-none-match")==tag: return Response(status_code=304,headers=headers)
                total=result_db.execute("SELECT count(*) FROM "+table+where,parameters).fetchone()[0]
                rr=result_db.execute("SELECT * FROM "+table+where+" ORDER BY "+order+" LIMIT ? OFFSET ?",[*parameters,limit,offset])
                items=[render(r) for r in rr]
                if resource == "freshness":
                    inventory, monitor = evidence_for_release(db, data_dir or ROOT / "data")
                    for item in items:
                        item.update(publication_metadata(item, inventory, monitor))
                if resource == "indicators" and items:
                    keys = [i["code"] for i in items]
                    placeholders = ",".join("?" for _ in keys)
                    scopes = db.execute(f"SELECT code,MIN(scope) AS scope FROM observations WHERE code IN ({placeholders}) "
                                        "GROUP BY code HAVING COUNT(DISTINCT scope)=1", keys)
                    by_code = {r["code"]:r["scope"] for r in scopes}
                    for item in items:
                        item["scope"] = by_code.get(item["code"])
                if resource=="reports":
                    from urllib.parse import quote
                    available=document_index(db)
                    for item in items:
                        item["ocr_status"]="unverified"
                        entry=available.get((item["document_id"],item["version"])) if not item.get("symbol") else None
                        if entry is None:
                            continue
                        path,record=entry
                        if record["download_status"]!="archived" or record["rights_status"]=="metadata_only":
                            continue
                        if record["conversion_status"]=="native_page_json":
                            item["ocr_status"]="native_text"
                        elif record["extraction_status"]=="ocr_review_required":
                            item["ocr_status"]="review_required"
                        if path:
                            item["pdf_path"]=base+"/documents/"+quote(item["document_id"],safe="")+"/"+quote(item["version"],safe="")+"/pdf"
                            item["attribution"]=record["attribution"]
                            item["license_url"]=record["rights_url"]
                return JSONResponse({"items":items,"total":total,"limit":limit,"offset":offset},headers=headers)
        return page
    for resource in RESOURCES:
        app.add_api_route(base+"/"+resource,route(resource),methods=["GET"],name=resource,response_model=Page)

    @app.get(base+"/terminal/bootstrap")
    def terminal_bootstrap(refresh: bool = Query(False)):
        from .terminal_service import get_bootstrap_payload
        with read() as db:
            return JSONResponse(get_bootstrap_payload(db, refresh=refresh), headers={"Cache-Control": "no-store"})

    @app.get(base+"/terminal/overview")
    def terminal_overview(timeframe: str = Query("1Y", pattern="^(1D|1W|1M|3M|6M|1Y|YTD|All|ALL)$"),
                          refresh: bool = Query(False)):
        from .terminal_service import get_overview_payload
        with read() as db:
            return JSONResponse(get_overview_payload(db, timeframe=timeframe, refresh=refresh), headers={"Cache-Control": "no-cache"})

    @app.get(base+"/terminal/macro")
    def terminal_macro():
        from .terminal_service import get_macro_payload
        with read() as db:
            return JSONResponse(get_macro_payload(db), headers={"Cache-Control": "no-cache"})

    @app.get(base+"/terminal/industries")
    def terminal_industries(fiscal_year: int | None = Query(None, ge=2015, le=2030)):
        from .terminal_service import get_industries_payload
        return JSONResponse(get_industries_payload(fiscal_year=fiscal_year), headers={"Cache-Control": "no-cache"})

    @app.get(base+"/terminal/bank/{symbol}")
    def terminal_bank_detail(symbol: str, years: int = Query(5, ge=0, le=15)):
        from .terminal_service import get_bank_detail_payload
        payload = get_bank_detail_payload(symbol, years=years)
        if payload is None:
            raise HTTPException(404, "Unknown bank symbol")
        return JSONResponse(payload, headers={"Cache-Control": "no-cache"})

    @app.get(base+"/terminal/bank/{symbol}/reports/{filename}")
    def terminal_bank_report_pdf(symbol: str, filename: str, preview: bool = Query(False)):
        from .terminal_service import resolve_bank_report_file
        path = resolve_bank_report_file(symbol, filename)
        if path is None:
            raise HTTPException(404, "Financial report PDF not found")
        sym = symbol.strip().upper()
        disposition = "inline" if preview else "attachment"
        return FileResponse(
            path,
            media_type="application/pdf",
            headers={
                "Cache-Control": "no-cache",
                "Content-Disposition": f'{disposition}; filename="{sym}_BCTC_{path.name}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(base+"/terminal/news")
    def terminal_news(source: str = Query("all", max_length=20), refresh: bool = Query(False)):
        from .news_proxy import get_news
        return JSONResponse(get_news(source=source, refresh=refresh), headers={"Cache-Control": "no-store"})

    if assets.is_dir():
        @app.middleware("http")
        async def _no_stale_frontend_cache(request: Request, call_next):
            response = await call_next(request)
            p = request.url.path
            if p == "/" or (p.startswith("/assets/") and (p.endswith(".js") or p.endswith(".css"))):
                response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            return response
        app.mount("/assets",StaticFiles(directory=str(assets)),name="assets")
        @app.get("/",include_in_schema=False)
        def index():
            return FileResponse(assets/"index.html", headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    return app


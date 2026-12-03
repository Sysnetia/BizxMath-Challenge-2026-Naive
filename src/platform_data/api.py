"""Local application API. Reads published rows and releases only."""
import asyncio
import hashlib
import hmac
import json
import os
import sqlite3
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .db import connection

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

def latest(db):
    row = db.execute("SELECT seq,release_id,created_at,changed_rows,changed_resources FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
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

def create_app(db_path, frontend=None):
    path = Path(db_path)
    assets = Path(frontend or ROOT / "frontend")
    app = FastAPI(title="BIZMATH data API",version="5.0")
    base="/api/v1"

    @app.exception_handler(sqlite3.OperationalError)
    async def unavailable_database(request, exc):
        return JSONResponse({"detail":"Release database unavailable. Check the local sync and database path."}, status_code=503)
    @app.get(base+"/health")
    def health():
        with connection(path,readonly=True) as db:
            r=latest(db)
            return {"status":"ok","release_id":r["release_id"],"schema_version":db.execute("PRAGMA user_version").fetchone()[0]}
    @app.get(base+"/release",response_model=Release)
    def release():
        with connection(path,readonly=True) as db:
            return latest(db)
    @app.get(base+"/ops/status")
    def ops(authorization: Annotated[str|None,Header()] = None):
        token=os.getenv("BIZMATH_OPS_TOKEN")
        if not token or not hmac.compare_digest((authorization or "").encode(),("Bearer "+token).encode()):
            raise HTTPException(403,"Operations access requires authorization")
        with connection(path,readonly=True) as db:
            return {"release":latest(db),"revisions":db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0]}
    @app.get(base+"/events")
    async def events(request: Request,last_event_id: Annotated[int|None,Header(ge=0)] = None):
        async def stream():
            with connection(path,readonly=True) as db:
                initial = latest(db)["seq"]
            # Send the current release on initial connect so changes between HTTP bootstrap and SSE cannot be missed.
            seq = initial - 1 if last_event_id is None or last_event_id > initial else last_event_id
            yield ": connected\n\n"
            while not await request.is_disconnected():
                with connection(path,readonly=True) as db:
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
        with connection(path,readonly=True) as db:
            r=db.execute("SELECT * FROM banks WHERE symbol=?",(symbol.upper(),)).fetchone()
            if not r:
                raise HTTPException(404,"Unknown bank")
            return render(r)
    def route(resource):
        def page(request: Request, code: str|None=Query(None,max_length=120), symbol: str|None=Query(None,max_length=10),
                 symbols: str|None=Query(None,max_length=160), scope: str|None=Query(None,max_length=50),
                 layer: str|None=Query(None,pattern="^(mvp|supporting)$"), frequency: str|None=Query(None,max_length=12),
                 start: str|None=Query(None,max_length=10), end: str|None=Query(None,max_length=10),
                 metric: str|None=Query(None,max_length=100), search: str|None=Query(None,max_length=150),
                 publisher: str|None=Query(None,max_length=100), report_type: str|None=Query(None,max_length=100),
                 exchange: str|None=Query(None,max_length=10), limit: int=Query(50,ge=1,le=500), offset: int=Query(0,ge=0)):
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
            if search:
                cols={"banks":["symbol","name"],"indicators":["code","name"],"reports":["title","publisher","report_type"],"source_health":["source_id","provider"]}.get(table,["code"])
                filters.append("("+ " OR ".join("instr(lower("+c+"),lower(?))>0" for c in cols)+")")
                parameters.extend([search]*len(cols))
            with connection(path,readonly=True) as db:
                db.execute("BEGIN")
                rel=latest(db)
                if table == "reports":
                    from .financial_release import can_read
                    table = "report_library"
                    if not can_read(db):
                        filters.append("symbol IS NULL")
                where = (" WHERE "+" AND ".join(filters)) if filters else ""
                financial = table in {"financial_facts","financial_quality","screener","benchmarks"}
                if financial:
                    from .financial_release import can_read
                    if not can_read(db):
                        return JSONResponse({"items":[],"total":0,"limit":limit,"offset":offset},
                                            headers={"Cache-Control":"no-store"})
                tag='"'+hashlib.sha256((rel["release_id"]+str(request.url.path)+"?"+str(request.url.query)).encode()).hexdigest()+'"'
                headers={"ETag":tag,"Cache-Control":"no-store" if financial else "no-cache"}
                if table=="report_library": headers["Cache-Control"]="no-store"
                if table!="report_library" and request.headers.get("if-none-match")==tag: return Response(status_code=304,headers=headers)
                total=db.execute("SELECT count(*) FROM "+table+where,parameters).fetchone()[0]
                rr=db.execute("SELECT * FROM "+table+where+" ORDER BY "+order+" LIMIT ? OFFSET ?",[*parameters,limit,offset])
                return JSONResponse({"items":[render(r) for r in rr],"total":total,"limit":limit,"offset":offset},headers=headers)
        return page
    for resource in RESOURCES:
        app.add_api_route(base+"/"+resource,route(resource),methods=["GET"],name=resource,response_model=Page)
    if assets.is_dir():
        app.mount("/assets",StaticFiles(directory=str(assets)),name="assets")
        @app.get("/",include_in_schema=False)
        def index():
            return FileResponse(assets/"index.html")
    return app

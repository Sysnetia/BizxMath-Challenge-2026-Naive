"""Manage one loopback BIZMATH instance per audience with the current OS user's profile."""
import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from .access import TeamAccess, access_path, enroll
from src.data_collection.macro_http import atomic_write, writer_lock

ROOT = Path(__file__).resolve().parents[2]
HOME = Path(os.getenv("BIZMATH_RUNTIME_HOME") or Path.home() / ".bizmath/v7")
CONFIG = HOME / "runtime.json"


def read_file(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def configure(key,value):
    settings=read_file(CONFIG)
    settings[key]=value
    atomic_write(CONFIG,(json.dumps(settings,indent=2)+"\n").encode())


def designer_id():
    return hashlib.sha256(os.fsencode(os.path.normcase(str(ROOT.resolve())))).hexdigest()[:16]


def address(mode,port,design=False):
    host="bizmath-research.localhost" if mode=="research" else "localhost"
    if design and mode=="research":
        host=f"bizmath-design-{designer_id()}.localhost"
    return f"http://{host}:{port}/"


def probe(port,path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}"+path,timeout=3) as response:
        return json.load(response)


def configured():
    cfg=read_file(CONFIG)
    data=Path(os.getenv("BIZMATH_DATA_DIR") or cfg.get("data_dir") or ROOT/"data").resolve()
    db=Path(os.getenv("BIZMATH_DATABASE_PATH") or cfg.get("db") or HOME/"public-snapshot.sqlite3").resolve()
    return cfg,data,db


def serve(args,port,control):
    import uvicorn
    from .api import create_app
    cfg,data,db=configured()
    pg=os.getenv("BIZMATH_POSTGRES_READ_DSN")
    backend=args.database or cfg.get("database","postgres" if pg else "offline")
    if args.design:
        backend=args.database or "offline"
        db=control.parent / "public-snapshot.sqlite3"
    host=urlsplit(address(args.mode,port,args.design)).hostname
    team=TeamAccess(access_path(),local_host=host) if args.mode=="research" else None
    if team:
        backend=args.database or "postgres"
    if backend=="postgres" and not pg:
        raise ValueError("Configure the read-only PostgreSQL connection or choose offline explicitly")
    if backend=="offline" and (args.design or not db.is_file()):
        from .etl import sync
        sync(ROOT/"data",db)
    team_pg=os.getenv("BIZMATH_POSTGRES_TEAM_METADATA_DSN") if team and backend=="postgres" else None
    app=create_app(db,mode=args.mode,data_dir=data,team=team,postgres_dsn=pg if backend=="postgres" else None,
                   team_postgres_dsn=team_pg)
    app.state.instance=args.instance
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,access_log=False,
                                         proxy_headers=False,timeout_graceful_shutdown=4))
    def monitor():
        while not server.should_exit:
            time.sleep(.25)
            if control.with_suffix(".stop").exists():
                server.should_exit=True
            opening=control.with_suffix(".open")
            if server.started and opening.exists():
                opening.unlink(missing_ok=True)
                url=address(args.mode,port,args.design)
                if team:
                    try:
                        url+="login#ticket="+team.ticket()
                    except PermissionError:
                        url+="login"
                webbrowser.open(url)
    threading.Thread(target=monitor,daemon=True).start()
    server.run()


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["backup","publish-backup","download-backup","restore","artifacts","sync-azure","source-health","cloud-check","cloud-status","cloud-trigger","refresh-offline","configure","pin-grant","remove-member","enroll-local","enroll-member","start","stop","status","serve","update","research-sync"])
    parser.add_argument("--mode",choices=["public","research"],default="public")
    parser.add_argument("--database",choices=["postgres","offline"])
    parser.add_argument("--design",action="store_true",help="Open the editable frontend and its public snapshot from this checkout")
    parser.add_argument("--data-dir",type=Path)
    parser.add_argument("--db",type=Path)
    parser.add_argument("--pg-bin",type=Path)
    parser.add_argument("--artifact-dir",type=Path)
    parser.add_argument("--node",type=Path)
    parser.add_argument("--port",type=int)
    parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--instance",help=argparse.SUPPRESS)
    parser.add_argument("--member")
    parser.add_argument("--destination",type=Path)
    parser.add_argument("--manifest",type=Path)
    parser.add_argument("--snapshot",help="Explicit approved blob snapshot digest for a transfer")
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--cost-reviewed",action="store_true")
    args=parser.parse_args(argv)
    if args.design and args.action not in {"start","stop","status","serve"}:
        parser.error("--design applies to start, stop, and status")
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    cfg,data,db=configured()
    if args.action=="configure":
        for key in ("data_dir","db","database","pg_bin","artifact_dir","node"):
            val=getattr(args,key)
            if val:
                configure(key,str(val.resolve()) if isinstance(val,Path) else val)
        return 0
    if args.action=="pin-grant":
        from .access import pin_grant
        if not args.snapshot:
            parser.error("Supply the reviewed handoff manifest SHA-256")
        pin_grant(access_path(),data,args.snapshot)
        return 0
    if args.action=="remove-member":
        if not args.member:
            parser.error("Supply --member to revoke its sessions")
        enroll(access_path(),args.member,remove=True)
        return 0
    if args.action.startswith("enroll-"):
        if args.action=="enroll-member" and not args.member:
            parser.error("--member is required")
        enroll(access_path(),args.member if args.action=="enroll-member" else None)
        return 0
    pg_bin=os.getenv("BIZMATH_PG_BIN") or cfg.get("pg_bin")
    if pg_bin:
        os.environ["PATH"]=str(pg_bin)+os.pathsep+os.environ.get("PATH","")
    if args.action=="refresh-offline":
        from .etl import sync
        result=sync(ROOT/"data",db)
        print(json.dumps(result))
        return 0
    if args.action=="publish-backup":
        if not args.manifest or (args.apply and (not args.cost_reviewed or not args.snapshot)):
            parser.error("Use a verified backup manifest. Applying requires its approved plan SHA and --cost-reviewed.")
        from .blob_recovery import publish_bundle
        print(json.dumps(publish_bundle((args.artifact_dir or ROOT/"docs").resolve(),args.manifest,args.snapshot if args.apply else None)))
        return 0
    if args.action=="download-backup":
        if not args.destination:
            parser.error("Provide a new --destination directory")
        from .blob_recovery import restore_bundle
        pin=args.manifest or ROOT/"docs/database/blob_publication.json"
        print(json.dumps(restore_bundle(read_file(pin),args.destination)))
        return 0
    if args.action in {"backup","restore","artifacts"}:
        if args.action=="artifacts":
            cmd=["src.platform_data.postgres_artifacts","--output",str(args.destination or ROOT/"docs")]
            if args.manifest:
                if not args.destination:
                    parser.error("A data-only backup refresh requires a new --destination directory")
                cmd += ["--refresh-backup", str(args.manifest)]
        elif args.action=="backup":
            cmd=["src.platform_data.postgres_backup","backup","--directory",str(args.destination or HOME/"backups")]
        else:
            if not args.manifest or not os.environ.get("BIZMATH_RESTORE_DSN"):
                parser.error("Restore requires --manifest and BIZMATH_RESTORE_DSN for a fresh recovery database")
            cmd=["src.platform_data.postgres_backup","restore","--manifest",str(args.manifest)]
        env=os.environ.copy()
        if args.action=="restore":
            env["BIZMATH_POSTGRES_ADMIN_DSN"]=env.pop("BIZMATH_RESTORE_DSN")
        return subprocess.call([sys.executable,"-m",*cmd],env=env,cwd=ROOT)
    if args.action in {"source-health","cloud-check","sync-azure"}:
        action="status" if args.action=="source-health" else args.action
        cmd=[sys.executable,"-m","src.pipeline",action,"--data-dir",str(data)]
        if args.apply:
            if action!="sync-azure" or not args.cost_reviewed or not args.snapshot:
                parser.error("Specify an approved transfer snapshot and --cost-reviewed")
            from src.pipeline import publish_azure
            from src.data_collection import azure_sync
            with azure_sync.connect() as service:
                result=publish_azure(data,service,args.snapshot,64*1024**2)
            print(json.dumps(result))
            return 0
        return subprocess.call(cmd,cwd=ROOT)
    if args.action in {"cloud-status","cloud-trigger"}:
        return subprocess.call([sys.executable,str(ROOT/"scripts/cloud_workflow.py"),"trigger" if args.action=="cloud-trigger" else "status"],cwd=ROOT)
    if args.action=="update":
        env={**os.environ,"BIZMATH_DATABASE_PATH":str(data/"raw/platform/bizmath-v7.sqlite3")}
        return subprocess.call([sys.executable,"-m","src.pipeline","daily","--data-dir",str(data)],cwd=ROOT,env=env)
    if args.action=="research-sync":
        from .research import sync, DB_NAME
        print(json.dumps(sync(data,data/"raw/platform"/DB_NAME)))
        return 0
    room=(HOME/"design"/designer_id() if args.design else HOME)/args.mode
    room.mkdir(mode=0o700,parents=True,exist_ok=True)
    receipt=room/"current.json"
    if args.action=="serve":
        if not args.instance or len(args.instance)!=32 or not all(c in "0123456789abcdef" for c in args.instance):
            parser.error("Use the start command")
        serve(args,args.port,room/args.instance)
        return 0
    with writer_lock(room/"operation.lock"):
        prior=read_file(receipt)
        port=args.port or prior.get("port")
        if not port:
            if args.design:
                if args.action!="start":
                    print(json.dumps({"mode":args.mode,"running":False}))
                    return 0 if args.action=="stop" else 1
                with socket.socket() as available:
                    available.bind(("127.0.0.1",0))
                    port=available.getsockname()[1]
            else:
                port=8776 if args.mode=="research" else 8775
        try:
            live=probe(port,"/instance")
        except OSError:
            live={}
        if live and (not prior or live.get("id")!=prior.get("instance")):
            raise ValueError("Port belongs to a different application")
        if args.action=="status":
            print(json.dumps({"mode":args.mode,"url":address(args.mode,port,args.design),"running":bool(live),
                              "health":probe(port,"/ready") if live else None}))
            return 0 if live else 1
        if args.action=="stop":
            if live:
                (room/(prior["instance"]+".stop")).touch()
                for _ in range(60):
                    time.sleep(.25)
                    try:
                        if probe(port,"/instance").get("id")!=prior["instance"]:
                            break
                    except OSError:
                        break
                else:
                    raise TimeoutError("The instance has not finished shutting down")
            print("STOPPED")
            return 0
        if not live:
            with socket.socket() as test:
                test.bind(("127.0.0.1",port))
            instance=secrets.token_hex(16)
            cmd=[sys.executable,"-m","src.platform_data.ops","serve","--mode",args.mode,"--port",str(port),"--instance",instance]
            if args.design:
                cmd.append("--design")
            if args.database:
                cmd+=["--database",args.database]
            kwargs={"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {"start_new_session":True}
            with (room/"server.log").open("ab") as log:
                proc=subprocess.Popen(cmd,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,**kwargs)
            prior={"instance":instance,"pid":proc.pid,"port":port}
            atomic_write(receipt,json.dumps(prior).encode())
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("Startup failed. Check the private server.log in the runtime directory.")
                try:
                    if probe(port,"/instance").get("id")==instance:
                        break
                except (ValueError,OSError):
                    pass
                time.sleep(.2)
            else:
                (room/(instance+".stop")).touch()
                raise TimeoutError("Platform startup timed out")
        try:
            ready=probe(port,"/ready")
        except OSError:
            if not live:
                (room/(prior["instance"]+".stop")).touch()
            if args.mode=="research":
                raise RuntimeError("Research storage unavailable. Check the configured PostgreSQL readers, or explicitly select --database offline for a permitted local snapshot. On a new device start public mode with BIZMATH.bat --design.")
            raise RuntimeError("Release unavailable. An offline snapshot can be started with --database offline.")
        chosen=args.database or cfg.get("database")
        if args.mode=="research":
            chosen=args.database or "postgres"
        elif args.design and not args.database:
            chosen="offline"
        if live and chosen and ready.get("database")!={"postgres":"postgresql","offline":"sqlite_snapshot"}[chosen]:
            raise RuntimeError("Another storage mode is already serving. Stop this instance before switching.")
        if not args.no_browser:
            (room/(prior["instance"]+".open")).touch()
        print(json.dumps({"mode":args.mode,"url":address(args.mode,port,args.design),**ready}))
        return 0


if __name__=="__main__":
    raise SystemExit(main())

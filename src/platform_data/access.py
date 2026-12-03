"""Loopback research sessions. Team enrollment is an administrator's local operation."""
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

COOKIE = "bizmath_team_session"
TTL = 3600
LOGIN = """<!doctype html><html lang="vi"><meta charset="UTF-8">
<title>Đăng nhập nhóm · BIZMATH</title><main><h1>Dữ liệu nội bộ BIZMATH</h1>
<form><p><label>Tài khoản nhóm <input name="name" autocomplete="username" required></label></p>
<p><label>Mật khẩu <input name="password" type="password" autocomplete="current-password" required></label></p>
<button>Đăng nhập</button></form><p role="alert"></p></main>
<script>
const form=document.querySelector("form"),notice=document.querySelector("[role=alert]");
async function login(body){try{const r=await fetch("/auth/session",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
if(r.ok){location.replace("/");return;} notice.textContent=r.status===429?"Vui lòng thử lại sau một phút.":"Thông tin đăng nhập chưa hợp lệ.";}
catch{notice.textContent="Chưa thể kết nối máy chủ.";}}
const ticket=new URLSearchParams(location.hash.slice(1)).get("ticket");
if(ticket){history.replaceState(null,"","/login");login({ticket});}
form.onsubmit=e=>{e.preventDefault();login(Object.fromEntries(new FormData(form)));form.password.value="";};
</script></html>"""


def principal():
    if os.name == "nt":
        import csv
        import subprocess
        line = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"], encoding="oem")
        return next(csv.reader([line.strip()]))[-1]
    return f"uid:{os.getuid()}"


def access_path():
    return Path(os.getenv("BIZMATH_TEAM_ACCESS_FILE") or Path.home() / ".bizmath/team-access.json")


def read_users(path):
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf8"))


def save_users(path,users):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        temp.write(json.dumps(users).encode())
    os.replace(temp.name,path)


def enroll(path,name=None,*,remove=False):
    users=read_users(path)
    if remove:
        users.setdefault("members",{}).pop(name,None)
        save_users(path,users)
        return
    if name:
        if len(name)>100 or not name.strip():
            raise ValueError("Invalid team member name")
        password = getpass.getpass("Team member password (at least 14 characters): ")
        if len(password)<14 or password!=getpass.getpass("Confirm password: "):
            raise ValueError("Password length or confirmation invalid")
        salt = secrets.token_bytes(16)
        users.setdefault("members", {})[name] = [salt.hex(), password_key(password,salt).hex()]
    else:
        users["local_principal"] = principal()
    save_users(path,users)


def pin_grant(path,data,manifest):
    from .research import _approval
    _approval(data)
    receipt=Path(data)/"raw/financials/internal_display_grant.json"
    payload=receipt.read_bytes()
    if json.loads(payload)["manifest_sha256"]!=manifest:
        raise ValueError("The reviewed handoff fingerprint changed")
    users=read_users(path)
    users["display_receipt_sha256"]=hashlib.sha256(payload).hexdigest()
    save_users(path,users)


def password_key(password, salt):
    return hashlib.scrypt(password.encode(),salt=salt,n=2**15,r=8,p=1,maxmem=64*1024**2)


class TeamAccess:
    def __init__(self, path, *, local_host="bizmath-research.localhost"):
        if local_host != "bizmath-research.localhost" and not re.fullmatch(r"bizmath-design-[0-9a-f]{16}\.localhost",local_host):
            raise ValueError("Use a loopback research hostname")
        self.local_host = local_host
        self.path = path
        self.sessions = {}
        self.tickets = {}
        self.failures = []
        self.lock = threading.Lock()

    def ticket(self):
        identity=principal()
        if read_users(self.path).get("local_principal") != identity:
            raise PermissionError("Enroll the operating-system account before opening research mode.")
        token=secrets.token_urlsafe(32)
        with self.lock:
            self.tickets={k:v for k,v in self.tickets.items() if v[0]>time.monotonic()}
            self.tickets[token]=(time.monotonic()+90,identity)
        return token

    def edition_allowed(self,data):
        try:
            receipt=Path(data)/"raw/financials/internal_display_grant.json"
            expected=read_users(self.path).get("display_receipt_sha256","")
            return hmac.compare_digest(expected,hashlib.sha256(receipt.read_bytes()).hexdigest())
        except (OSError,ValueError,TypeError):
            return False

    def authorized(self, request):
        item=self.sessions.get(request.cookies.get(COOKIE))
        if not item or item[0]<=time.monotonic():
            return False
        users=read_users(self.path)
        kind,name,digest=item[1]
        return (users.get("local_principal")==name if kind=="os"
                else users.get("members",{}).get(name)==digest)

    def login(self, body):
        now=time.monotonic()
        users=read_users(self.path)
        with self.lock:
            self.sessions={k:v for k,v in self.sessions.items() if v[0]>now}
            self.failures=[v for v in self.failures if v>now-60]
            if len(self.failures)>=10:
                raise HTTPException(429,"Try again in one minute")
            ticket=self.tickets.pop(body.get("ticket"),None)
            identity=None
            if ticket and ticket[0]>now and users.get("local_principal")==ticket[1]:
                identity=("os",ticket[1],None)
            elif "password" in body:
                name=body.get("name","")
                entry=users.get("members",{}).get(name)
                value=password_key(body["password"],bytes.fromhex(entry[0]) if entry else bytes(16))
                if entry and hmac.compare_digest(value,bytes.fromhex(entry[1])):
                    identity=("member",name,entry)
            if not identity:
                self.failures.append(now)
                raise HTTPException(401,"Invalid team login")
            token=secrets.token_urlsafe(32)
            self.sessions[token]=(now+TTL,identity)
            return token

    def install(self,app):
        # No proxy headers or forwarded host identities are trusted by research mode.
        app.add_middleware(TrustedHostMiddleware,allowed_hosts=[self.local_host,"localhost","127.0.0.1","[::1]"])
        @app.middleware("http")
        async def boundary(request,call_next):
            if request.url.path not in {"/login","/auth/session","/ready","/instance"} and not self.authorized(request):
                reply=RedirectResponse("/login",303) if request.url.path=="/" else JSONResponse({"detail":"Team sign-in required"},401)
            else:
                reply=await call_next(request)
            reply.headers.update({"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Frame-Options":"DENY","X-Content-Type-Options":"nosniff"})
            return reply

        @app.get("/login",include_in_schema=False)
        def login_page():
            return HTMLResponse(LOGIN)

        @app.post("/auth/session",include_in_schema=False)
        async def authenticate(request:Request):
            if request.headers.get("origin")!=str(request.base_url).rstrip("/") or request.headers.get("content-type","").split(";")[0]!="application/json":
                raise HTTPException(403,"Same-origin JSON required")
            payload=bytearray()
            async for chunk in request.stream():
                if len(payload)+len(chunk)>4096:
                    raise HTTPException(413,"Login request too large")
                payload.extend(chunk)
            try:
                body=json.loads(payload)
            except (UnicodeError,ValueError):
                raise HTTPException(400,"Invalid JSON")
            if not isinstance(body,dict) or any(not isinstance(v,str) for v in body.values()):
                raise HTTPException(400,"Invalid fields")
            token=self.login(body)
            response=JSONResponse({"status":"authenticated"})
            response.set_cookie(COOKIE,token,httponly=True,samesite="strict",max_age=TTL,secure=request.url.scheme=="https")
            return response

        @app.post("/auth/logout",include_in_schema=False)
        def logout(request:Request):
            if request.headers.get("origin")!=str(request.base_url).rstrip("/"):
                raise HTTPException(403,"Same origin required")
            self.sessions.pop(request.cookies.get(COOKIE),None)
            response=JSONResponse({"status":"signed_out"})
            response.delete_cookie(COOKIE)
            return response

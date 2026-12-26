"""Loopback-only development BFF. Tokens and API keys stay in this process."""

import asyncio
import logging
import secrets
import time
from contextlib import asynccontextmanager
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .bootstrap import setup
from .common import CLIENTS, GATE, HTTP, ISSUER, PEOPLE, ROOT, SAML, WEB
from .console import router as console_router
from .oidc import authorize, exchange

status = {"ready": False, "message": "起動中"}
sessions = {}
pending = {}
vault = {}


def progress(message):
    status.update(ready=False, message=message)
    print(message, flush=True)


async def initialize():
    try:
        public, keys = await asyncio.to_thread(setup, progress)
        vault.update(public=public, keys=keys)
        status.update(ready=True, message="接続確認済み")
    except Exception:
        logging.getLogger(__name__).exception("Lab initialization failed")
        progress("初期化に失敗しました。docker compose logs web を確認してください。")
        status["failed"] = True


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(initialize())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "web"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.method == "POST" and (
        request.headers.get("origin") != WEB or request.headers.get("x-lab") != "1"
    ):
        return JSONResponse({"error": "InvalidOrigin"}, status_code=403)
    for cache in (sessions, pending):
        for sid, item in list(cache.items()):
            if item["exp"] + (300 if cache is sessions else 0) <= time.time():
                cache.pop(sid, None)
    r = await call_next(request)
    r.headers.update(
        {
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        }
    )
    return r


@app.get("/")
def index():
    return FileResponse(ROOT / "app/index.html")


@app.get("/lab.css")
def css():
    return FileResponse(ROOT / "app/lab.css", media_type="text/css")


@app.get("/lab.js")
def js():
    return FileResponse(ROOT / "app/lab.js", media_type="text/javascript")


@app.get("/status")
def state(request: Request):
    s = sessions.get(request.cookies.get("lab"))
    return {
        **status,
        "people": [
            {k: p[k] for k in ("username", "name", "employee_id", "department", "job_title")}
            for p in PEOPLE
        ],
        "expired": bool(s and s["exp"] <= time.time()),
        "claims": s["claims"] if s and s["exp"] > time.time() else None,
    }


@app.get("/health")
def health():
    return JSONResponse(status, status_code=200 if status["ready"] else 503)


@app.get("/login")
def login(client: str = "hr-portal", scope: bool = True):
    if not status["ready"] or client not in CLIENTS:
        raise HTTPException(400, "Not ready or unknown client")
    url, state, verifier = authorize(client, scope)
    sid = secrets.token_urlsafe(32)
    pending[sid] = {
        "exp": time.time() + 300,
        "state": state,
        "verifier": verifier,
        "client": client,
    }
    r = RedirectResponse(url, status_code=303)
    r.set_cookie("flow", sid, max_age=300, httponly=True, samesite="lax", path="/callback")
    return r


@app.get("/callback")
def callback(request: Request, code: str = "", state: str = "", iss: str = ""):
    item = pending.pop(request.cookies.get("flow"), None)
    if (
        not item
        or not code
        or not secrets.compare_digest(item["state"].encode(), state.encode())
        or (iss and iss != ISSUER)
    ):
        return RedirectResponse("/?error=login", 303)
    try:
        token, c, id_token = exchange(item["client"], code, item["verifier"], vault["public"])
    except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError):
        return RedirectResponse("/?error=token", 303)
    sessions.pop(request.cookies.get("lab"), None)
    sid = secrets.token_urlsafe(32)
    fields = (
        "sub",
        "azp",
        *SAML,
        "iss",
        "aud",
        "scope",
        "exp",
    )
    sessions[sid] = {
        "exp": c["exp"],
        "token": token,
        "id_token": id_token,
        "claims": {k: c.get(k) for k in fields},
    }
    r = RedirectResponse("/", 303)
    r.delete_cookie("flow", path="/callback")
    r.set_cookie(
        "lab", sid, max_age=max(1, int(c["exp"] - time.time()) + 300), httponly=True, samesite="lax"
    )
    return r


@app.post("/leave")
def leave(request: Request):
    item = sessions.pop(request.cookies.get("lab"), None)
    target = WEB + "/"
    if item:
        target = (
            ISSUER
            + "/protocol/openid-connect/logout?"
            + urlencode({"id_token_hint": item["id_token"], "post_logout_redirect_uri": WEB + "/"})
        )
    r = JSONResponse({"location": target})
    r.delete_cookie("lab")
    return r


@app.post("/call")
def call(request: Request, path: str = "me", mode: str = "normal"):
    session = sessions.get(request.cookies.get("lab"))
    if not session or session["exp"] <= time.time():
        raise HTTPException(401, "LoginRequired")
    if path not in ["me"] + ["employees/" + u["employee_id"] for u in PEOPLE]:
        raise HTTPException(400, "BadPath")
    client = session["claims"]["azp"]
    if mode == "other":
        client = next(x for x in CLIENTS if x != client)
    if mode not in ("normal", "other", "invalid", "missing"):
        raise HTTPException(400, "BadMode")
    headers = {"x-api-key": "invalid" if mode == "invalid" else vault["keys"][client]}
    if mode != "missing":
        headers["Authorization"] = "Bearer " + session["token"]
    try:
        res = HTTP.get(GATE + "/hr/" + path, headers=headers)
    except httpx.HTTPError:
        raise HTTPException(502, "GatewayUnavailable")
    try:
        result = res.json()
    except ValueError:
        result = {"error": "NonJSONResponse"}
    if isinstance(result, dict) and "fault" in result:
        result = {"error": result["fault"].get("detail", {}).get("errorcode", "ApigeeError")}
    return JSONResponse(result, status_code=res.status_code)


@app.get("/lab-jwks")
def lab_jwks():
    from .keys import JWK

    return {"keys": [JWK]}


# Local operations share the origin check, cache policy and CSP above.
app.include_router(console_router)

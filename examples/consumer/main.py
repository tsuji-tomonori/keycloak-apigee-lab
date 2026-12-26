"""A standalone server-side client. No imports from the lab's provisioning code."""

import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .settings import load

cfg = load(os.environ)
oauth = OAuth()
provider = oauth.register(
    "login",
    client_id=cfg.client_id,
    client_secret=cfg.client_secret,
    server_metadata_url=cfg.discovery,
    client_kwargs={
        "scope": "openid employee:read",
        "code_challenge_method": "S256",
        "token_endpoint_auth_method": "client_secret_post",
        "trust_env": False,
    },
)


@asynccontextmanager
async def lifespan(app):
    metadata = await provider.load_server_metadata()
    if metadata["issuer"] != cfg.issuer:
        raise RuntimeError("Unexpected discovery issuer")
    for k in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        endpoint = urlsplit(metadata[k])
        issuer = urlsplit(cfg.issuer)
        if (endpoint.scheme, endpoint.netloc) != (issuer.scheme, issuer.netloc):
            raise RuntimeError("Unexpected discovery endpoint")
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=cfg.session_key,
    session_cookie="consumer_flow",
    max_age=300,
    same_site="lax",
    https_only=cfg.env == "production",
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(cfg.callback).hostname])


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        }
    )
    return response


@app.get("/")
async def index():
    return HTMLResponse(f"""<!doctype html><html lang="ja"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>社員情報の確認</title>
    <h1>社員情報の確認</h1><p>接続環境　{cfg.env}</p>
    <p><a href="/login">ログインして、自分の社員情報を取得する</a></p></html>""")


@app.get("/login")
async def login(request: Request):
    return await provider.authorize_redirect(request, cfg.callback, **cfg.authorize_params)


@app.get("/callback")
async def callback(request: Request):
    try:
        tokens = await provider.authorize_access_token(request)
        if not tokens.get("userinfo", {}).get("sub") or not tokens.get("access_token"):
            raise ValueError("Incomplete OIDC response")
    except (OAuthError, httpx.HTTPError, ValueError, KeyError):
        return JSONResponse({"error": "LoginFailed"}, status_code=401)
    finally:
        request.session.clear()
    # The access token and API key are used server-side for one request.
    headers = {"Authorization": "Bearer " + tokens["access_token"], "x-api-key": cfg.key}
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False) as client:
            res = await client.get(cfg.api + "/me", headers=headers)
        if res.status_code != 200:
            return JSONResponse(
                {"error": "APIDenied", "status": res.status_code},
                status_code=res.status_code if res.status_code in (401, 403) else 502,
            )
        body = res.json()
        allowed = ("employee_id", "department_code", "job_title", "azp")
        # Keep the result only, so the browser can leave the one-time callback URL.
        request.session["result"] = {k: body[k] for k in allowed if isinstance(body.get(k), str)}
    except (httpx.HTTPError, ValueError, AttributeError):
        return JSONResponse({"error": "APIUnavailable"}, status_code=502)
    return RedirectResponse("/result", 303)


@app.get("/result")
async def result(request: Request):
    body = request.session.pop("result", None)
    if body is None:
        return RedirectResponse("/", 303)
    return {"environment": cfg.env, "employee": body}

"""Small Auth0-compatible HTTP surface for local integration testing only."""

import base64
import json
import os
import re
import secrets
import subprocess
import threading
import time
from urllib.parse import unquote_plus, urlencode

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import apigee_api, identity
from .common import AUD, HTTP, ISSUER, KC, PEOPLE, ROOT, SAML
from .keys import ISS, JWK, KID, MGT, SECRET, SIGNER
from .registrations import EXTRA
from .web import status, vault

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
clients = {}
users = {}
grants = {}
lock = threading.RLock()
META = json.loads((ROOT / "config/metadata.json").read_text())
for person in PEOPLE:
    user = person["username"]
    uid = "samlp|entra|" + user
    info = META["users"].get(user, {})
    users[uid] = {
        "user_id": uid,
        "email": user + "@example.test",
        "name": person["name"],
        "app_metadata": info.get("app_metadata", {}),
        "user_metadata": info.get("user_metadata", {}),
    }


def ready():
    if not status["ready"]:
        raise HTTPException(503, "lab_not_ready")


@app.middleware("http")
async def nocache(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(HTTPException)
async def failed(request, exc):
    return JSONResponse(
        {"statusCode": exc.status_code, "error": str(exc.detail), "message": str(exc.detail)},
        status_code=exc.status_code,
    )


@app.exception_handler(httpx.HTTPError)
async def fail_service(request, exc):
    return JSONResponse({"error": "upstream_error"}, status_code=502)


def token(payload):
    now = int(time.time())
    return jwt.encode(
        {
            **payload,
            "iat": now,
            "iss": ISS,
            "exp": min(now + 900, payload.get("exp", now + 900)),
            "jti": secrets.token_hex(16),
        },
        SIGNER,
        algorithm="RS256",
        headers={"kid": KID},
    )


def check_bearer(req, audience):
    try:
        prefix, t = req.headers["authorization"].split(" ", 1)
        if prefix.lower() != "bearer":
            raise ValueError
        return jwt.decode(
            t,
            SIGNER.public_key(),
            issuer=ISS,
            audience=audience,
            algorithms=["RS256"],
            options={"require": ["sub", "exp", "iat"]},
        )
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(401, "invalid_token")


def management(request: Request):
    ready()
    if check_bearer(request, MGT)["sub"] != "local-provisioner@clients":
        raise HTTPException(403, "forbidden")


admin = [Depends(management)]


def get_client(cid):
    if cid not in clients:
        raise HTTPException(404, "unknown_client")
    return clients[cid]


def clean(record):
    return {k: v for k, v in record.items() if not k.startswith("_")}


def metadata(previous, patch):
    if patch is None or patch == {}:
        return {}
    if not isinstance(patch, dict):
        raise HTTPException(400, "invalid_metadata")
    return {k: v for k, v in {**previous, **patch}.items() if v is not None}


def validate(rec):
    if not isinstance(rec.get("name"), str) or not rec["name"].strip():
        raise HTTPException(400, "name_required")
    if rec.get("app_type") not in ("regular_web", "non_interactive"):
        raise HTTPException(400, "only_confidential_clients")
    if not isinstance(rec["callbacks"], list):
        raise HTTPException(400, "invalid_callback")
    for url in rec["callbacks"]:
        if (
            not isinstance(url, str)
            or not re.fullmatch(
                r"https?://(?:localhost|127\.0\.0\.1):[1-9][0-9]{0,4}/[a-zA-Z0-9_/-]+", url
            )
            or int(url.split(":")[2].split("/")[0]) > 65535
        ):
            raise HTTPException(400, "use_exact_loopback_callbacks")
    if (
        not isinstance(rec["grant_types"], list)
        or not rec["grant_types"]
        or any(x not in ("authorization_code", "client_credentials") for x in rec["grant_types"])
    ):
        raise HTTPException(400, "unsupported_grant_type")
    meta = rec["client_metadata"]
    if (
        not isinstance(meta, dict)
        or len(meta) > 10
        or any(not isinstance(v, str) or len(v) > 255 or len(k) > 255 for k, v in meta.items())
    ):
        raise HTTPException(400, "invalid_client_metadata")
    if rec.get("token_endpoint_auth_method", "client_secret_post") not in (
        "client_secret_post",
        "client_secret_basic",
    ):
        raise HTTPException(400, "only_client_secret_post_or_basic")


def init_clients(secrets_by_name):
    for name, spec in EXTRA.items():
        clients[name] = {
            "client_id": name,
            "name": name,
            "app_type": "regular_web",
            "client_secret": secrets_by_name[name],
            "callbacks": [spec["callback_url"]],
            "client_metadata": META["clients"].get(name, {}),
            "grant_types": ["authorization_code"],
            "_seed": True,
        }


def view(rec, fields=None, include_fields=True):
    item = clean(rec)
    if fields:
        chosen = set(fields.split(","))
        return {k: v for k, v in item.items() if (k in chosen) == include_fields}
    return item


@app.get("/api/v2/clients", dependencies=admin)
def list_clients(
    page: int = 0,
    per_page: int = 50,
    include_totals: bool = False,
    fields: str = "",
    include_fields: bool = True,
):
    with lock:
        rows = [view(r, fields, include_fields) for r in clients.values()]
    start = page * per_page
    items = rows[start : start + per_page]
    return (
        {
            "clients": items,
            "total": len(rows),
            "length": len(items),
            "limit": per_page,
            "start": start,
        }
        if include_totals
        else items
    )


@app.post("/api/v2/clients", dependencies=admin, status_code=201)
def create_client(body: dict):
    with lock:
        if set(body) - {
            "name",
            "app_type",
            "callbacks",
            "client_metadata",
            "grant_types",
            "description",
            "token_endpoint_auth_method",
            "oidc_conformant",
        }:
            raise HTTPException(400, "unsupported_client_option")
        kind = body.get("app_type", "regular_web")
        default = "client_credentials" if kind == "non_interactive" else "authorization_code"
        item = {
            **clean(body),
            "client_id": secrets.token_urlsafe(24),
            "client_secret": secrets.token_urlsafe(36),
            "app_type": kind,
            "callbacks": body.get("callbacks", []),
            "grant_types": body.get("grant_types", [default]),
            "client_metadata": body.get("client_metadata", {}),
        }
        validate(item)
        identity.manage_client(item, "create")
        clients[item["client_id"]] = item
        return clean(item)


@app.get("/api/v2/clients/{cid}", dependencies=admin)
def read_client(cid: str, fields: str = "", include_fields: bool = True):
    return view(get_client(cid), fields, include_fields)


@app.patch("/api/v2/clients/{cid}", dependencies=admin)
def patch_client(cid: str, body: dict):
    with lock:
        old = get_client(cid)
        allowed = {
            "name",
            "client_metadata",
            "description",
            "callbacks",
            "grant_types",
            "token_endpoint_auth_method",
        }
        if set(body) - allowed or (old.get("_seed") and set(body) - {"client_metadata"}):
            raise HTTPException(400, "unsupported_client_update")
        if "client_metadata" in body:
            body["client_metadata"] = metadata(old["client_metadata"], body["client_metadata"])
        new = {**old, **body}
        validate(new)
        if set(body) - {"client_metadata", "description"}:
            identity.manage_client(new, "update")
        clients[cid] = new
        return clean(new)


@app.delete("/api/v2/clients/{cid}", dependencies=admin)
def delete_client(cid: str):
    with lock:
        item = get_client(cid)
        if item.get("_seed"):
            raise HTTPException(409, "seed_client")
        identity.manage_client(item, "delete")
        clients.pop(cid)
        for gid in list(grants):
            if grants[gid]["client_id"] == cid:
                grants.pop(gid)
        return Response(status_code=204)


@app.post("/api/v2/client-grants", dependencies=admin, status_code=201)
def grant(body: dict):
    with lock:
        cid = body.get("client_id", "")
        c = get_client(cid)
        if (
            "client_credentials" not in c["grant_types"]
            or body.get("audience") != AUD
            or not isinstance(body.get("scope"), list)
            or not set(body["scope"]) <= {"employee:read"}
        ):
            raise HTTPException(400, "invalid_grant")
        if any(g["client_id"] == cid for g in grants.values()):
            raise HTTPException(409, "duplicate_grant")
        gid = "cgr_" + secrets.token_hex(8)
        grants[gid] = {"client_id": cid, "audience": AUD, "scope": body["scope"], "id": gid}
        return grants[gid]


@app.get("/api/v2/client-grants", dependencies=admin)
def list_grants(
    client_id: str = "",
    audience: str = "",
    include_totals: bool = False,
    cursor: str = Query("", alias="from"),
    take: int = Query(50, ge=1, le=100),
):
    with lock:
        rows = [
            g
            for g in grants.values()
            if (not client_id or client_id == g["client_id"])
            and (not audience or g["audience"] == audience)
        ]
    start = 0
    if cursor:
        try:
            start = [g["id"] for g in rows].index(cursor) + 1
        except ValueError:
            raise HTTPException(400, "unknown_cursor")
    items = rows[start : start + take]
    if not include_totals:
        return items
    result = {"client_grants": items}
    if start + take < len(rows):
        result["next"] = items[-1]["id"]
    return result


@app.patch("/api/v2/client-grants/{gid}", dependencies=admin)
def update_grant(gid: str, body: dict):
    with lock:
        if gid not in grants:
            raise HTTPException(404, "not_found")
        if set(body) != {"scope"} or body["scope"] not in ([], ["employee:read"]):
            raise HTTPException(400, "invalid_scope")
        grants[gid] = {**grants[gid], "scope": body["scope"]}
        return grants[gid]


@app.delete("/api/v2/client-grants/{gid}", dependencies=admin)
def revoke(gid: str):
    with lock:
        if not grants.pop(gid, None):
            raise HTTPException(404, "not_found")
    return Response(status_code=204)


@app.get("/api/v2/users-by-email", dependencies=admin)
def by_email(email: str):
    return [v for v in users.values() if v["email"] == email]


@app.get("/api/v2/users", dependencies=admin)
def list_users(
    page: int = Query(0, ge=0),
    per_page: int = Query(50, ge=1, le=100),
    include_totals: bool = False,
    fields: str = "",
    include_fields: bool = True,
    q: str = "",
):
    if q:
        raise HTTPException(400, "use_users_by_email")
    start = page * per_page
    rows = list(users.values())
    items = [view(v, fields, include_fields) for v in rows[start : start + per_page]]
    if not include_totals:
        return items
    return {
        "users": items,
        "start": start,
        "limit": per_page,
        "length": len(items),
        "total": len(rows),
    }


@app.get("/api/v2/users/{uid}", dependencies=admin)
def user_by_id(uid: str):
    if uid not in users:
        raise HTTPException(404, "user_not_found")
    return users[uid]


@app.patch("/api/v2/users/{uid}", dependencies=admin)
def patch_user(uid: str, body: dict):
    with lock:
        old = user_by_id(uid)
        if set(body) - {"app_metadata", "user_metadata"}:
            raise HTTPException(400, "only_metadata")
        users[uid] = {**old, **{k: metadata(old[k], v) for k, v in body.items()}}
        return users[uid]


@app.get("/.well-known/jwks.json")
def jwks():
    return {"keys": [JWK]}


@app.get("/.well-known/openid-configuration")
def discovery():
    return {
        "issuer": ISS,
        "authorization_endpoint": ISS + "authorize",
        "token_endpoint": ISS + "oauth/token",
        "userinfo_endpoint": ISS + "userinfo",
        "jwks_uri": ISS + ".well-known/jwks.json",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "client_credentials"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
        "scopes_supported": ["openid", "profile", "email", "employee:read"],
        "code_challenge_methods_supported": ["S256"],
    }


@app.get("/authorize")
def authorize(request: Request):
    ready()
    q = dict(request.query_params)
    c = get_client(q.get("client_id", ""))
    if (
        q.get("redirect_uri") not in c["callbacks"]
        or q.get("audience", AUD) != AUD
        or "authorization_code" not in c["grant_types"]
        or q.get("response_type") != "code"
        or q.get("code_challenge_method") != "S256"
        or "openid" not in q.get("scope", "").split()
        or not q.get("state")
        or not q.get("code_challenge")
    ):
        raise HTTPException(400, "invalid_request")
    args = {
        k: q[k]
        for k in [
            "response_type",
            "scope",
            "state",
            "nonce",
            "client_id",
            "redirect_uri",
            "code_challenge",
            "code_challenge_method",
            "prompt",
            "login_hint",
        ]
        if k in q
    }
    args["kc_idp_hint"] = "entra"
    return RedirectResponse(ISSUER + "/protocol/openid-connect/auth?" + urlencode(args), 302)


def run_action(c, person, scope):
    event = {
        "client": {
            "client_id": c["client_id"],
            "name": c["name"],
            "metadata": c["client_metadata"],
        },
        "resource_server": {"identifier": AUD},
        "transaction": {
            "requested_scopes": scope.split(),
            "protocol": "oidc-basic-profile" if person else "oauth2-client-credentials",
        },
    }
    if person:
        event.update(user=person, connection={"name": "entra", "strategy": "samlp"})
    try:
        out = subprocess.run(
            ["node", str(ROOT / "app/run-action.cjs")],
            input=json.dumps(event),
            text=True,
            capture_output=True,
            check=True,
            timeout=5,
            env={"PATH": os.environ["PATH"]},
        )
        claims = json.loads(out.stdout)
    except (subprocess.SubprocessError, ValueError):
        raise HTTPException(403, "action_failed_or_denied")
    protected = {
        "sub",
        "iss",
        "exp",
        "iat",
        "aud",
        "azp",
        "scope",
        "roles",
        "permissions",
        "client_id",
        "jti",
        "nonce",
        "cnf",
        "nbf",
        "typ",
        "gty",
        *SAML,
    }
    if any(protected.intersection(obj) for obj in claims.values()) or len(out.stdout) > 16384:
        raise HTTPException(400, "reserved_or_excessive_claims")
    return claims


def issue(data):
    cid = data.get("client_id", "")
    secret = data.get("client_secret", "")
    grant = data.get("grant_type")
    audience = data.get("audience")
    if not isinstance(secret, str) or not isinstance(cid, str):
        raise HTTPException(401, "invalid_client")
    if cid == "local-provisioner":
        if (
            grant != "client_credentials"
            or audience != MGT
            or not secrets.compare_digest(secret.encode(), SECRET.encode())
        ):
            raise HTTPException(401, "invalid_client")
        return {
            "token_type": "Bearer",
            "expires_in": 900,
            "access_token": token({"sub": cid + "@clients", "aud": MGT}),
        }
    c = clients.get(cid)
    if not c or not secrets.compare_digest(secret.encode(), c["client_secret"].encode()):
        raise HTTPException(401, "invalid_client")
    if grant not in c["grant_types"] or audience not in (None, AUD):
        raise HTTPException(403, "unauthorized_client")
    if grant == "client_credentials":
        g = next((a for a in grants.values() if a["client_id"] == cid), None)
        if not g or audience != AUD:
            raise HTTPException(403, "missing_client_grant")
        scope = data.get("scope") or " ".join(g["scope"])
        if not set(scope.split()) <= set(g["scope"]):
            raise HTTPException(403, "invalid_scope")
        claims = run_action(c, None, scope)
        return {
            "token_type": "Bearer",
            "scope": scope,
            "expires_in": 900,
            "access_token": token(
                {
                    **claims["access"],
                    "aud": AUD,
                    "azp": cid,
                    "scope": scope,
                    "sub": cid + "@clients",
                    "typ": "Bearer",
                    "gty": "client-credentials",
                }
            ),
        }
    if data.get("redirect_uri") not in c["callbacks"] or not data.get("code_verifier"):
        raise HTTPException(400, "invalid_grant")
    r = HTTP.post(
        KC + "/realms/auth0/protocol/openid-connect/token",
        data={
            k: data.get(k)
            for k in (
                "grant_type",
                "client_id",
                "client_secret",
                "code",
                "redirect_uri",
                "code_verifier",
            )
        },
    )
    if not r.is_success:
        raise HTTPException(400, "invalid_grant")
    result = r.json()
    try:

        def decode(k, aud):
            return jwt.decode(
                result[k],
                vault["public"],
                issuer=ISSUER,
                audience=aud,
                algorithms=["RS256"],
                options={"require": ["exp", "sub", "iat"]},
            )

        a = decode("access_token", AUD)
        i = decode("id_token", cid)
        if a["azp"] != cid or a["sub"] != i["sub"] or a["typ"] != "Bearer":
            raise ValueError
        username = a["preferred_username"]
        person = users["samlp|entra|" + username]
    except (KeyError, ValueError, jwt.PyJWTError):
        raise HTTPException(401, "invalid_upstream_token")
    attrs = {k: a[k] for k in SAML if k in a}
    scope = a.get("scope", "")
    claims = run_action(c, {**person, **attrs}, scope)
    base = {"sub": person["user_id"], "azp": cid, "exp": a["exp"]}
    access = {**base, **attrs, **claims["access"], "aud": AUD, "scope": scope, "typ": "Bearer"}
    ident = {
        **base,
        "aud": cid,
        **claims["id"],
        **{k: i[k] for k in ("nonce", "name", "email", "auth_time") if k in i},
    }
    return {
        "access_token": token(access),
        "id_token": token(ident),
        "scope": scope,
        "token_type": "Bearer",
        "expires_in": max(0, a["exp"] - int(time.time())),
    }


@app.post("/oauth/token")
async def oauth_token(request: Request):
    from starlette.concurrency import run_in_threadpool

    ready()
    data = (
        await request.json()
        if "application/json" in request.headers.get("content-type", "")
        else dict(await request.form())
    )
    if not isinstance(data, dict) or any(
        not isinstance(data[k], str)
        for k in (
            "client_id",
            "client_secret",
            "scope",
            "code",
            "grant_type",
            "redirect_uri",
            "code_verifier",
        )
        if k in data
    ):
        raise HTTPException(400, "invalid_request")
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("basic "):
        try:
            cid, secret = base64.b64decode(auth[6:], validate=True).decode().split(":", 1)
        except ValueError:
            raise HTTPException(401, "invalid_client")
        data.update(client_id=unquote_plus(cid), client_secret=unquote_plus(secret))
    return await run_in_threadpool(issue, data)


@app.get("/userinfo")
def info(request: Request):
    t = check_bearer(request, AUD)
    if t["sub"] not in users:
        raise HTTPException(403, "not_a_user")
    return {
        "sub": t["sub"],
        **{
            k: users[t["sub"]][k]
            for k, scope in [("email", "email"), ("name", "profile")]
            if scope in t["scope"].split()
        },
    }


app.include_router(apigee_api.router)

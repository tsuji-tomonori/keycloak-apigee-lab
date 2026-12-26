"""Local console BFF. Only named operations are exposed to the browser."""

import secrets
import time
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, quote, urlsplit

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from .common import AUD, ISSUER, PEOPLE, ROOT, SAML, WEB
from .keys import GOOGLE, ISS, MGT, ORIGIN, SECRET, SIGNER
from .oidc import authorize

router = APIRouter(prefix="/console")
ORG = "/v1/organizations/lab"
CALLBACK = WEB + "/console/callback"
COOKIE = "console-session"
flows = {}
sessions = {}


@router.get("")
def page():
    return FileResponse(ROOT / "app/console.html")


@router.get("/style.css")
def css():
    return FileResponse(ROOT / "app/console.css", media_type="text/css")


@router.get("/ui.js")
def script():
    return FileResponse(ROOT / "app/console.js", media_type="text/javascript")


class LocalAPIs:
    def __init__(self, client):
        self.client = client
        self.token = None

    async def send(self, method, path, **kwargs):
        headers = {}
        if path.startswith("/api/v2/"):
            if not self.token:
                data = await self.send(
                    "POST",
                    "/oauth/token",
                    json={
                        "grant_type": "client_credentials",
                        "audience": MGT,
                        "client_id": "local-provisioner",
                        "client_secret": SECRET,
                    },
                )
                self.token = data["access_token"]
            headers["authorization"] = "Bearer " + self.token
        elif path.startswith(ORG + "/"):
            headers["authorization"] = "Bearer " + GOOGLE
        response = await self.client.request(method, path, headers=headers, **kwargs)
        if response.is_error:
            try:
                error = response.json().get("error", "invalid_input")
            except ValueError:
                error = "service_error"
            raise HTTPException(response.status_code, error)
        if response.is_redirect:
            return response.headers["location"]
        return response.json() if response.content else None

    async def application(self, cid):
        app = await self.send("GET", "/api/v2/clients/" + quote(cid, safe=""))
        if CALLBACK not in app.get("callbacks", []):
            raise HTTPException(400, "console_callback_required")
        return app


@asynccontextmanager
async def services():
    from . import control

    control.ready()
    for cache in (flows, sessions):
        for sid, item in list(cache.items()):
            if item["exp"] <= time.time():
                cache.pop(sid, None)
    transport = httpx.ASGITransport(app=control.app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
        yield LocalAPIs(client)


def visible_app(row):
    return {
        "name": row["name"],
        "developer": row["developerEmail"],
        "client_id": next(a["value"] for a in row["attributes"] if a["name"] == "auth0_client_id"),
        "products": row["apiProducts"],
    }


@router.post("/state")
async def state(request: Request):
    from . import apigee_api

    async with services() as api:
        clients = []
        page_index = 0
        while True:
            batch = await api.send(
                "GET",
                "/api/v2/clients",
                params={
                    "fields": "client_id,name,app_type,client_metadata,callbacks,grant_types",
                    "page": page_index,
                    "per_page": 100,
                },
            )
            clients.extend(batch)
            if len(batch) < 100:
                break
            page_index += 1
        users = await api.send("GET", "/api/v2/users")
        products = await api.send("GET", ORG + "/apiproducts?expand=true")
        developers = await api.send("GET", ORG + "/developers?expand=true")
        apps = []
        for dev in developers["developer"]:
            endpoint = ORG + "/developers/" + quote(dev["email"], safe="") + "/apps?expand=true"
            rows = await api.send("GET", endpoint)
            apps.extend(visible_app(r) for r in rows["app"])
        proxies = await api.send("GET", ORG + "/apis")
        bases = {"employee-api": "/hr", **apigee_api.active}
        for proxy in proxies["proxies"]:
            proxy["base"] = bases.get(proxy["name"])
            proxy["revision"] = (
                1
                if proxy["name"] == "employee-api"
                else apigee_api.active_revision.get(proxy["name"])
            )
        session = sessions.get(request.cookies.get(COOKIE))
        return {
            "clients": clients,
            "users": users,
            "apps": apps,
            "developers": developers["developer"],
            "products": products["apiProduct"],
            "proxies": proxies["proxies"],
            "callback": CALLBACK,
            "saml": SAML,
            "people": [
                {k: p.get(k) for k in ("username", "name", "department", *SAML)} for p in PEOPLE
            ],
            "tokens": session["claims"] if session else None,
        }


class Application(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    metadata: dict[str, str]
    product: str = Field(default="", pattern=r"^[a-zA-Z0-9_-]{0,80}$")


@router.post("/application")
async def create_application(body: Application):
    async with services() as api:
        client = await api.send(
            "POST",
            "/api/v2/clients",
            json={
                "name": body.name,
                "app_type": "regular_web",
                "callbacks": [CALLBACK],
                "grant_types": ["authorization_code", "client_credentials"],
                "client_metadata": body.metadata,
            },
        )
        cid = client["client_id"]
        try:
            await api.send(
                "POST",
                "/api/v2/client-grants",
                json={
                    "client_id": cid,
                    "audience": AUD,
                    "scope": ["employee:read"],
                },
            )
            if body.product:
                await register_app(api, "web-" + cid[:10], "demo@example.test", cid, body.product)
        except HTTPException:
            await api.send("DELETE", "/api/v2/clients/" + cid)
            raise
        return {"client_id": cid}


class Metadata(BaseModel):
    client_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    metadata: dict[str, str | None]


@router.post("/metadata")
async def edit_metadata(body: Metadata):
    async with services() as api:
        await api.send(
            "PATCH", "/api/v2/clients/" + body.client_id, json={"client_metadata": body.metadata}
        )
    return {"saved": True}


class User(BaseModel):
    username: str
    app_metadata: dict
    user_metadata: dict


@router.post("/user")
async def edit_user(body: User):
    if body.username not in {p["username"] for p in PEOPLE}:
        raise HTTPException(404, "user_not_found")
    async with services() as api:
        await api.send(
            "PATCH",
            "/api/v2/users/" + quote("samlp|entra|" + body.username, safe=""),
            json=body.model_dump(exclude={"username"}),
        )
    return {"saved": True}


async def register_app(api, name, email, cid, product):
    await api.send(
        "POST",
        ORG + "/developers/" + quote(email, safe="") + "/apps",
        json={
            "name": name,
            "apiProducts": [product],
            "attributes": [{"name": "auth0_client_id", "value": cid}],
        },
    )


class Resource(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,62}$")
    base: str = Field(default="", pattern=r"^(?:/[A-Za-z][A-Za-z0-9_-]{0,62})?$")
    proxy: str = ""
    employees: bool = False
    client_id: str = ""
    product: str = ""
    email: str = ""
    first: str = ""
    last: str = ""


@router.post("/resources/{kind}")
async def create_resource(kind: str, body: Resource):
    from .bundle import bundle

    async with services() as api:
        if kind == "proxies" and body.base:
            existing = await api.send("GET", ORG + "/apis")
            if any(p["name"] == body.name for p in existing["proxies"]):
                raise HTTPException(409, "already_exists")
            rev = await api.send(
                "POST",
                ORG + "/apis",
                params={"action": "import", "name": body.name},
                files={"file": ("proxy.zip", bundle(body.name, body.base), "application/zip")},
            )
            try:
                await api.send(
                    "POST",
                    ORG
                    + f"/environments/test/apis/{body.name}/revisions/{rev['revision']}/deployments",
                )
            except HTTPException:
                if rev["revision"] == "1":
                    await api.send("DELETE", ORG + "/apis/" + body.name)
                raise
        elif kind == "products":
            await api.send(
                "POST",
                ORG + "/apiproducts",
                json={
                    "name": body.name,
                    "proxies": [body.proxy],
                    "environments": ["test"],
                    "apiResources": ["/me", "/employees/*"] if body.employees else ["/me"],
                },
            )
        elif kind == "developers":
            await api.send(
                "POST",
                ORG + "/developers",
                json={
                    "email": body.email,
                    "userName": body.name,
                    "firstName": body.first,
                    "lastName": body.last,
                },
            )
        elif kind == "apps":
            if not body.client_id or not body.email or "@" not in body.email:
                raise HTTPException(400, "invalid_input")
            await register_app(api, body.name, body.email, body.client_id, body.product)
        else:
            raise HTTPException(400, "invalid_input")
    return {"saved": True}


class Login(BaseModel):
    client_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    scope: bool = True


@router.post("/login")
async def login(body: Login):
    url, state, verifier = authorize(body.client_id, body.scope)
    nonce = secrets.token_urlsafe(24)
    query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    query.update(redirect_uri=CALLBACK, nonce=nonce, audience=AUD)
    async with services() as api:
        await api.application(body.client_id)
        location = await api.send("GET", "/authorize", params=query)
    if not location.startswith(ISSUER + "/protocol/openid-connect/auth?"):
        raise HTTPException(502, "unexpected_login_endpoint")
    sid = secrets.token_urlsafe(32)
    flows[sid] = {
        "client": body.client_id,
        "exp": time.time() + 300,
        "state": state,
        "nonce": nonce,
        "verifier": verifier,
    }
    result = JSONResponse({"location": location})
    result.set_cookie(
        "console-flow", sid, httponly=True, samesite="lax", path="/console/callback", max_age=300
    )
    return result


def save_tokens(response, request, pair, cid, nonce=None):
    def decode(key, audience):
        return jwt.decode(
            pair[key],
            SIGNER.public_key(),
            algorithms=["RS256"],
            issuer=ISS,
            audience=audience,
            options={"require": ["exp", "iat", "sub", "azp"]},
        )

    access = decode("access_token", AUD)
    if access["azp"] != cid or access["typ"] != "Bearer":
        raise ValueError()
    claims = {"access": access}
    if nonce:
        ident = decode("id_token", cid)
        if ident.get("nonce") != nonce or ident["sub"] != access["sub"] or ident["azp"] != cid:
            raise ValueError()
        claims["id"] = ident
    sessions.pop(request.cookies.get(COOKIE), None)
    sid = secrets.token_urlsafe(32)
    sessions[sid] = {"claims": claims, "token": pair["access_token"], "exp": access["exp"]}
    response.set_cookie(
        COOKIE,
        sid,
        httponly=True,
        samesite="lax",
        path="/console",
        max_age=max(1, int(access["exp"] - time.time())),
    )
    return response


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = "", iss: str = ""):
    flow = flows.pop(request.cookies.get("console-flow"), None)
    error = RedirectResponse("/console?error=login#test", 303)
    if (
        not flow
        or not code
        or flow["exp"] <= time.time()
        or iss not in ("", ISSUER)
        or not secrets.compare_digest(state.encode(), flow["state"].encode())
    ):
        return error
    try:
        async with services() as api:
            client = await api.application(flow["client"])
            pair = await api.send(
                "POST",
                "/oauth/token",
                json={
                    "grant_type": "authorization_code",
                    "client_id": client["client_id"],
                    "client_secret": client["client_secret"],
                    "code": code,
                    "code_verifier": flow["verifier"],
                    "redirect_uri": CALLBACK,
                },
            )
        result = RedirectResponse("/console#test", 303)
        result.delete_cookie("console-flow", path="/console/callback")
        return save_tokens(result, request, pair, flow["client"], flow["nonce"])
    except (KeyError, ValueError, httpx.HTTPError, jwt.PyJWTError, HTTPException):
        return error


@router.post("/machine")
async def machine(request: Request, body: Login):
    async with services() as api:
        client = await api.application(body.client_id)
        pair = await api.send(
            "POST",
            "/oauth/token",
            json={
                "grant_type": "client_credentials",
                "audience": AUD,
                "client_id": body.client_id,
                "client_secret": client["client_secret"],
            },
        )
    return save_tokens(JSONResponse({"issued": True}), request, pair, body.client_id)


@router.post("/clear")
def clear(request: Request, response: Response):
    sessions.pop(request.cookies.get(COOKIE), None)
    response.delete_cookie(COOKIE, path="/console")
    return {"cleared": True}


class Call(BaseModel):
    app: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    developer: str = Field(pattern=r"^[A-Za-z0-9._+-]+@[a-zA-Z0-9.-]+$")
    path: str
    base: str
    mode: str = "normal"


@router.post("/call")
async def call(request: Request, body: Call):
    from . import apigee_api

    session = sessions.get(request.cookies.get(COOKIE))
    if not session or session["exp"] <= time.time():
        raise HTTPException(401, "login_required")
    if (
        body.path not in ["/me"] + ["/employees/" + p["employee_id"] for p in PEOPLE]
        or body.base not in ["/hr", *apigee_api.active.values()]
        or body.mode not in ("normal", "invalid", "missing")
    ):
        raise HTTPException(400, "invalid_input")
    async with services() as api:
        row = await api.send(
            "GET", ORG + "/developers/" + quote(body.developer, safe="") + "/apps/" + body.app
        )
    headers = {
        "x-api-key": "invalid" if body.mode == "invalid" else row["credentials"][0]["consumerKey"]
    }
    if body.mode != "missing":
        headers["Authorization"] = "Bearer " + session["token"]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=apigee_api.forward), base_url="http://localhost:8888"
    ) as forward:
        result = await forward.get(body.base + body.path, headers=headers)
    try:
        data = result.json()
    except ValueError:
        data = {"error": "NonJSONResponse"}
    if "fault" in data:
        data = {"error": data["fault"].get("detail", {}).get("errorcode", "ApigeeError")}
    return {"status": result.status_code, "body": data}

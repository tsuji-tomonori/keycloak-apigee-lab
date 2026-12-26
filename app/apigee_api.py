"""Subset of Apigee v1, backed by the dedicated emulator's test-resource bundle."""

import re
import secrets
import threading
from copy import deepcopy

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import gateway
from .common import ALL_CLIENTS, GATE, HTTP, ISSUER
from .keys import GOOGLE, ISS
from .web import status, vault


def admin(request: Request, org: str):
    if not status["ready"]:
        raise HTTPException(503, "not_ready")
    if org != "lab":
        raise HTTPException(404, "unknown_org")
    if not secrets.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + GOOGLE).encode()
    ):
        raise HTTPException(401, "invalid_local_credential")


router = APIRouter(prefix="/v1/organizations/{org}", dependencies=[Depends(admin)])
forward = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
forward.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
guard = threading.RLock()
store = gateway.fixtures()
stable = {}
current = {}
reserved = {
    f: {x["name" if f != "developers.json" else "email"] for x in items}
    for f, items in store.items()
    if f != "maps.json"
}


def initialize(keys):
    stable.update(keys)
    current.update(keys)


def sync(data):
    # The emulator rotates every key on full test bundle replacement.
    gateway.resources(data)
    result = HTTP.get(gateway.BASE + "/test/developerapps").raise_for_status().json()
    live = {a["name"]: a["credentials"][0] for a in result}
    if set(live) != {a["name"] for a in data["developerapps.json"]}:
        raise RuntimeError("Emulator resource mismatch")
    current.clear()
    current.update({name: cred["consumerKey"] for name, cred in live.items()})
    vault["keys"].update({name: current[name] for name in ALL_CLIENTS})
    for k in list(stable):
        if k not in live:
            del stable[k]
    for k in live:
        stable.setdefault(k, current[k])
    store.update(data)


def commit(data):
    previous = deepcopy(store)
    try:
        sync(data)
    except Exception:
        try:
            sync(previous)
        except Exception:
            current.clear()
            status.update(
                ready=False,
                failed=True,
                message="Apigee の復元に失敗しました。web を再起動してください。",
            )
        raise HTTPException(502, "emulator_sync_failed")


def public(row):
    item = deepcopy(row)
    if "developerEmail" in row:
        item["attributes"] = [v for v in row["attributes"] if v["name"] != "lab_issuer"]
        item["status"] = "approved"
        item["credentials"] = [
            {
                "consumerKey": stable[row["name"]],
                "status": "approved",
                "apiProducts": [
                    {"apiproduct": p, "status": "approved"} for p in row["apiProducts"]
                ],
            }
        ]
    return item


def matches(data, f, owner=None):
    return [r for r in data[f] if owner is None or r.get("developerEmail") == owner]


def find(data, f, name, owner=None):
    for row in matches(data, f, owner):
        if row["email" if f == "developers.json" else "name"] == name:
            return row
    raise HTTPException(404, "not_found")


def product(row):
    if row.get("environments", ["test"]) != ["test"]:
        raise HTTPException(400, "only_test_environment")
    if row.get("operationGroup") or row.get("quota") or row.get("approvalType", "auto") != "auto":
        raise HTTPException(400, "only_auto_approval_and_classic_paths")
    paths = row.get("apiResources", [])
    proxies = row.get("proxies", [])
    if (
        not isinstance(paths, list)
        or not paths
        or not all(isinstance(p, str) and p.startswith("/") for p in paths)
    ):
        raise HTTPException(400, "explicit_apiResources_required")
    if not proxies or not isinstance(proxies, list) or any(p not in deployed() for p in proxies):
        raise HTTPException(400, "use_deployed_proxy_names")
    return {
        **row,
        "approvalType": "auto",
        "displayName": row.get("displayName", row["name"]),
        "environments": ["test"],
        "attributes": row.get("attributes", []),
    }


def deployed():
    return {x["application"] for x in HTTP.get(gateway.BASE + "/tree").raise_for_status().json()}


def normalize(data, f, row, owner):
    if f == "developers.json":
        if not re.fullmatch("[A-Za-z0-9._+-]+@[a-zA-Z0-9.-]+", row.get("email", "")) or not all(
            row.get(k) for k in ("userName", "firstName", "lastName")
        ):
            raise HTTPException(400, "invalid_developer")
        return row
    if not re.fullmatch("[A-Za-z0-9_-]{1,80}", row.get("name", "")):
        raise HTTPException(400, "invalid_name")
    if f == "products.json":
        return product(row)
    find(data, "developers.json", owner)
    products = row.get("apiProducts", [])
    if not products or not isinstance(products, list):
        raise HTTPException(400, "apiProducts_required")
    for p in products:
        find(data, "products.json", p)
    attrs = row.get("attributes", [])
    if not isinstance(attrs, list) or not all(
        isinstance(x, dict) and isinstance(x.get("name"), str) and isinstance(x.get("value"), str)
        for x in attrs
    ):
        raise HTTPException(400, "invalid_attributes")
    attrs = [a for a in attrs if a["name"] != "lab_issuer"]
    ids = [a["value"] for a in attrs if a["name"] == "auth0_client_id"]
    if len(ids) != 1 or not ids[0]:
        raise HTTPException(400, "auth0_client_id_attribute_required")
    attrs.append({"name": "lab_issuer", "value": ISSUER if ids[0] in ALL_CLIENTS else ISS})
    return {
        "name": row["name"],
        "displayName": row.get("displayName", row["name"]),
        "developerEmail": owner,
        "attributes": attrs,
        "expiryType": "never",
        "callbackUrl": row.get("callbackUrl", ""),
        "apiProducts": products,
    }


def change(method, f, name, owner, body):
    with guard:
        d = deepcopy(store)
        key = "email" if f == "developers.json" else "name"
        if method == "POST":
            name = body.get(key)
            if any(r[key] == name for r in d[f]):
                raise HTTPException(409, "already_exists")
            row = normalize(d, f, body, owner)
            d[f].append(row)
        else:
            old = find(d, f, name, owner)
            if name in reserved[f]:
                raise HTTPException(409, "seed_resource")
            if method == "DELETE":
                if any(
                    (f == "developers.json" and a["developerEmail"] == name)
                    or (f == "products.json" and name in a["apiProducts"])
                    for a in d["developerapps.json"]
                ):
                    raise HTTPException(409, "in_use")
                d[f].remove(old)
            else:
                row = normalize(d, f, {**old, **body, key: name}, owner)
                d[f][d[f].index(old)] = row
        commit(d)
        return public(row) if method != "DELETE" else {"name": name}


def collection(path, f, key):
    if f == "developerapps.json":

        @router.get(path)
        def ls(developer: str, expand: bool = False):
            with guard:
                return {
                    key: [public(r) if expand else r["name"] for r in matches(store, f, developer)]
                }

        @router.post(path, status_code=201)
        def add(developer: str, body: dict):
            return change("POST", f, None, developer, body)

        @router.get(path + "/{name}")
        def get(developer: str, name: str):
            with guard:
                return public(find(store, f, name, developer))

        @router.put(path + "/{name}")
        def put(developer: str, name: str, body: dict):
            return change("PUT", f, name, developer, body)

        @router.delete(path + "/{name}")
        def delete(developer: str, name: str):
            return change("DELETE", f, name, developer, {})
    else:

        @router.get(path)
        def list_all(expand: bool = False):
            with guard:
                return {
                    key: [
                        public(r)
                        if expand
                        else {k: v for k, v in r.items() if k in ("name", "email")}
                        for r in store[f]
                    ]
                }

        @router.post(path, status_code=201)
        def create(body: dict):
            return change("POST", f, None, None, body)

        @router.get(path + "/{name}")
        def fetch(name: str):
            with guard:
                return public(find(store, f, name))

        @router.put(path + "/{name}")
        def update(name: str, body: dict):
            return change("PUT", f, name, None, body)

        @router.delete(path + "/{name}")
        def remove(name: str):
            return change("DELETE", f, name, None, {})


collection("/developers", "developers.json", "developer")
collection("/apiproducts", "products.json", "apiProduct")
collection("/developers/{developer}/apps", "developerapps.json", "app")

revisions = {}
active = {}
active_revision = {}


@router.post("/apis", status_code=201)
def import_proxy(name: str, action: str, file: UploadFile):
    from .bundle import check

    if action != "import" or name == "employee-api":
        raise HTTPException(400, "unsupported_import")
    try:
        base = check(name, file.file.read(262145))
    except Exception:
        raise HTTPException(400, "expected_local_proxy_template")
    with guard:
        versions = revisions.setdefault(name, [])
        versions.append(base)
        return {"name": name, "revision": str(len(versions)), "basepaths": [base]}


@router.get("/apis")
def proxies():
    with guard:
        return {"proxies": [{"name": n} for n in sorted({"employee-api", *revisions})]}


@router.get("/apis/{name}")
def proxy(name: str):
    with guard:
        if name == "employee-api":
            return {"name": name, "revision": ["1"]}
        if name not in revisions:
            raise HTTPException(404, "not_found")
        return {"name": name, "revision": [str(i + 1) for i in range(len(revisions[name]))]}


@router.post("/environments/test/apis/{name}/revisions/{rev}/deployments")
def deploy(name: str, rev: int, override: bool = False):
    with guard:
        if name not in revisions or not 1 <= rev <= len(revisions[name]):
            raise HTTPException(404, "unknown_revision")
        if name in active and not override:
            raise HTTPException(409, "already_deployed")
        base = revisions[name][rev - 1]
        if base == "/hr" or any(v == base and k != name for k, v in active.items()):
            raise HTTPException(409, "base_path_conflict")
        new = {**active, name: base}
        try:
            gateway.proxy(extra=new)
        except Exception:
            raise HTTPException(502, "deploy_failed")
        active.update(new)
        active_revision[name] = rev
        return {"environment": "test", "apiProxy": name, "revision": str(rev)}


@router.delete("/apis/{name}")
def remove_proxy(name: str):
    with guard:
        if name not in revisions:
            raise HTTPException(404, "unknown_proxy")
        if name in active:
            raise HTTPException(409, "still_deployed")
        return {"name": name, "revision": [str(i + 1) for i in range(len(revisions.pop(name)))]}


@router.delete("/environments/test/apis/{name}/revisions/{rev}/deployments")
def undeploy(name: str, rev: int):
    with guard:
        if active_revision.get(name) != rev:
            raise HTTPException(404, "not_deployed")
        if any(name in row["proxies"] for row in store["products.json"]):
            raise HTTPException(409, "in_use")
        new = {k: v for k, v in active.items() if k != name}
        try:
            gateway.proxy(extra=new)
        except Exception:
            raise HTTPException(502, "undeploy_failed")
        del active[name], active_revision[name]
        return {}


@forward.get("/{path:path}")
def send(request: Request, path: str):
    if not status["ready"]:
        raise HTTPException(503, "not_ready")
    if not re.fullmatch(r"[A-Za-z0-9_/-]+", path):
        raise HTTPException(400, "invalid_path")
    with guard:
        given = request.headers.get("x-api-key", "")
        name = next(
            (n for n, k in stable.items() if secrets.compare_digest(given.encode(), k.encode())),
            None,
        )
        headers = {"authorization": request.headers.get("authorization", "")}
        if given:
            headers["x-api-key"] = current.get(name, "invalid")
        res = HTTP.get(
            GATE + "/" + path, params=request.query_params.multi_items(), headers=headers
        )
        return Response(
            res.content,
            status_code=res.status_code,
            headers={
                "Cache-Control": "no-store",
                "Content-Type": res.headers.get("content-type", "application/json"),
            },
        )

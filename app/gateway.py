"""Apigee Emulator 2.0.4 local management endpoints, private to this stack."""

import io
import json
import os
import zipfile

from .common import ALL_CLIENTS, AUD, HTTP, ISSUER, ROOT
from .registrations import EXTRA

BASE = os.getenv("MGMT", "http://apigee:8080") + "/v1/emulator"
TARGET = os.getenv("TARGET", "http://backend:8000")


def upload(path, files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, body in files.items():
            bundle.writestr(name, body)
    r = HTTP.post(
        BASE + path, files={"file": ("bundle.zip", data.getvalue(), "application/zip")}, timeout=90
    )
    if not r.is_success:
        raise RuntimeError(f"Apigee {path} {r.status_code} {r.text[:650]}")
    return r.text


def fixtures():
    files = {p.name: p.read_bytes() for p in (ROOT / "apigee/tests").glob("*.json")}
    apps = json.loads(files["developerapps.json"])
    for name, meta in EXTRA.items():
        apps.append(
            {
                "name": name,
                "displayName": name,
                "developerEmail": "demo@example.test",
                "callbackUrl": meta["callback_url"],
                "expiryType": "never",
                "apiProducts": [meta["product"]],
                "attributes": [{"name": "auth0_client_id", "value": name}],
            }
        )
    for row in apps:
        row["attributes"].append({"name": "lab_issuer", "value": ISSUER})
    files["developerapps.json"] = json.dumps(apps)
    return {k: json.loads(v) for k, v in files.items()}


def resources(data=None):
    return upload(
        "/setup/tests", {k: json.dumps(v).encode() for k, v in (data or fixtures()).items()}
    )


def proxy(public=None, extra=None):
    from .bundle import template
    from .common import KC
    from .keys import JWK

    signing = (
        HTTP.get(KC + "/realms/auth0/protocol/openid-connect/certs")
        .raise_for_status()
        .json()["keys"]
    )
    jwks = json.dumps(
        {"keys": [JWK] + [k for k in signing if k.get("alg") == "RS256" and k.get("use") == "sig"]}
    )
    names = {"employee-api": "/hr", **(extra or {})}
    files = {
        "src/main/apigee/environments/test/env.json": '{"name":"test"}',
        "src/main/apigee/environments/test/deployments.json": json.dumps(
            {"proxies": [{"name": n} for n in names]}
        ),
    }
    for name, path in names.items():
        for relative, body in template(name, path).items():
            files[f"src/main/apigee/apiproxies/{name}/" + relative] = (
                body.replace("@TARGET@", TARGET).replace("@JWKS@", jwks).replace("@AUD@", AUD)
            )
    return upload("/deploy?environment=test", files)


def keys():
    apps = HTTP.get(BASE + "/test/developerapps").raise_for_status().json()
    return {a["name"]: a["credentials"][0]["consumerKey"] for a in apps if a["name"] in ALL_CLIENTS}

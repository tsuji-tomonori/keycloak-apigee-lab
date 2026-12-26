"""Single owner of the two throwaway realms and this emulator."""

import json
import os
import tempfile
import time
from pathlib import Path

import httpx

from . import gateway, identity
from .common import ALL_CLIENTS, AUD, HTTP, ISSUER, KC
from .registrations import EXTRA
from .smoke import smoke


def wait_for(name, url):
    print("Waiting for", name, flush=True)
    for _ in range(160):
        try:
            if HTTP.get(url, timeout=4).is_success:
                return
        except httpx.HTTPError:
            time.sleep(2)
            continue
        time.sleep(2)
    raise RuntimeError(name + " startup timed out")


def setup(progress):
    progress("Keycloak を起動中")
    wait_for("Keycloak", KC + "/realms/master")
    progress("2 つの Realm と社員アカウントを登録中")
    public, client_secrets = identity.configure()
    progress("Apigee と FastAPI の起動を確認中")
    wait_for("FastAPI", gateway.TARGET + "/health")
    wait_for("Apigee", gateway.BASE + "/tree")
    progress("Developer・Product・App・Proxy を登録中")
    gateway.resources()
    keys = gateway.keys()
    if set(keys) != set(ALL_CLIENTS) or len(set(keys.values())) != len(ALL_CLIENTS):
        raise RuntimeError("Expected one distinct key per App")
    gateway.proxy(public)
    progress("user02 で SAML ログインと API の許可・拒否を確認中")
    for attempt in range(10):
        try:
            smoke(public, keys)
            break
        except Exception:
            if attempt == 9:
                raise
            time.sleep(3)
    config = {
        name: {
            "OIDC_ISSUER": ISSUER,
            "OIDC_CLIENT_ID": name,
            "OIDC_CLIENT_SECRET": client_secrets[name],
            "OIDC_REDIRECT_URI": meta["callback_url"],
            "OIDC_AUDIENCE": AUD,
            "API_BASE_URL": "http://localhost:8888/hr",
            "APIGEE_API_KEY": keys[name],
        }
        for name, meta in EXTRA.items()
    }
    path = Path("/tmp/consumer-config.json")
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(config, out)
    os.replace(out.name, path)
    from . import control

    control.init_clients(client_secrets)
    control.apigee_api.initialize(keys)
    print("PASS  SAML -> PKCE -> Apigee -> FastAPI | http://localhost:3000", flush=True)
    return public, keys

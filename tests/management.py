"""Exercise dynamic provisioning, real SAML, token enrichment and gateway enforcement."""

import base64
import os
import secrets
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import jwt
import requests

from app.oidc import authorize
from app.smoke import Form
from examples.provision import (
    AUD,
    CALLBACK,
    GetToken,
    apigee,
    local_only,
    management,
    provision,
)

ISS = "https://localhost:4443/"
NS = AUD + "/"


def login(c):
    url, state, verifier = authorize(c.client_id)
    nonce = secrets.token_urlsafe(24)
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items() if k != "kc_idp_hint"}
    q.update(
        audience=AUD, redirect_uri=CALLBACK, nonce=nonce, scope="openid profile email employee:read"
    )
    url = ISS + "authorize?" + urlencode(q)
    data = None
    saml = False
    with requests.Session() as browser:
        for _ in range(20):
            if url.startswith(CALLBACK + "?"):
                out = parse_qs(urlsplit(url).query)
                assert saml and out.get("state") == [state] and "code" in out
                # A confidential client sends both the secret and the PKCE verifier.
                r = browser.post(
                    ISS + "oauth/token",
                    data=dict(
                        client_id=c.client_id,
                        client_secret=c.client_secret,
                        grant_type="authorization_code",
                        redirect_uri=CALLBACK,
                        code=out["code"][0],
                        code_verifier=verifier,
                    ),
                    timeout=30,
                )
                r.raise_for_status()
                pair = r.json()
                ident = decode(pair["id_token"], c.client_id)
                assert ident["nonce"] == nonce
                return pair["access_token"], decode(pair["access_token"], AUD), ident
            if not (
                url.startswith(ISS + "authorize?")
                or url.startswith("http://localhost:8180/realms/")
            ):
                raise RuntimeError("Unexpected redirect")
            r = browser.request(
                "POST" if data is not None else "GET",
                url,
                data=data,
                allow_redirects=False,
                timeout=30,
            )
            for cookie in browser.cookies:
                cookie.secure = False  # Same localhost-only workaround as app/smoke.py.
            data = None
            if r.is_redirect:
                url = urljoin(url, r.headers["Location"])
                continue
            r.raise_for_status()
            form = Form()
            form.feed(r.text)
            data = form.params
            if "password" in data and "/realms/entra/" in url:
                data.update(username="user02", password="Lab-pass-123")
            elif "SAMLResponse" in data:
                assert b"urn:example:hr:cost-center" in base64.b64decode(data["SAMLResponse"])
                saml = True
            elif "SAMLRequest" not in data:
                raise RuntimeError("Unexpected SAML form")
            url = urljoin(url, form.action)
    raise RuntimeError("No callback")


def decode(value, aud):
    jwks = requests.get(ISS + ".well-known/jwks.json", timeout=10).json()
    return jwt.decode(
        value,
        jwt.PyJWK.from_dict(jwks["keys"][0]).key,
        algorithms=["RS256"],
        issuer=ISS,
        audience=aud,
    )


def main():
    local_only()
    auth = management()
    name = "test-" + secrets.token_hex(4)
    from app.bundle import bundle

    path = "/" + name
    imported = apigee(
        "POST",
        "apis",
        params={"action": "import", "name": name},
        files={"file": ("proxy.zip", bundle(name, path), "application/zip")},
    )
    deployment = f"environments/test/apis/{name}/revisions/{imported['revision']}/deployments"
    apigee("POST", deployment)
    c, key = provision(auth, name, name)
    print("PASS SDK provisioning + Apigee resources", flush=True)
    assert auth.clients.get(c.client_id).client_metadata["system_code"] == "HR01"
    uid = "samlp|entra|user02"
    before = auth.users.get(uid)
    try:
        assert uid in {u.user_id for u in auth.users.list(per_page=2)}
        assert c.client_id in {row.client_id for row in auth.clients.list(per_page=1)}
        (grant,) = list(auth.client_grants.list(client_id=c.client_id))
        assert grant.audience == AUD
        assert auth.client_grants.update(grant.id, scope=[]).scope == []
        auth.client_grants.update(grant.id, scope=["employee:read"])
        print("PASS SDK users / clients / client grants pagination and update", flush=True)
        auth.users.update(
            uid, app_metadata={"region": "test-region"}, user_metadata={"language": "en"}
        )
        raw, first, ident = login(c)
        assert (first["employee_id"], first["department_code"], first["job_title"]) == (
            "E002",
            "D001",
            "課長",
        )
        assert first[NS + "system_code"] == "HR01" and first[NS + "tier"] == "standard"
        assert first[NS + "cost_center"] == "CC-01" and first[NS + "approval_limit"] == 50000
        assert first[NS + "region"] == "test-region" and ident[NS + "language"] == "en"
        assert NS + "language" not in first and NS + "approval_limit" not in ident
        print("PASS signed SAML / PKCE / RS256 / post-login", flush=True)

        def api(path, token, consumer=key):
            return requests.get(
                "http://localhost:8888/" + name + "/" + path,
                headers={"Authorization": "Bearer " + token, "x-api-key": consumer},
                timeout=20,
            )

        response = api("me", raw)
        assert response.status_code == 200, (response.status_code, response.text[:180])
        assert response.json()["azp"] == c.client_id
        assert api("employees/E002", raw).status_code == 401
        assert api("me", raw, "invalid").status_code == 401
        auth.clients.update(c.client_id, client_metadata={"tier": "premium"})
        _, second, _ = login(c)
        assert second[NS + "tier"] == "premium" and decode(raw, AUD)[NS + "tier"] == "standard"
        m2m = GetToken(os.environ["AUTH0_DOMAIN"], c.client_id, c.client_secret).client_credentials(
            audience=AUD
        )
        machine = decode(m2m["access_token"], AUD)
        assert machine[NS + "tier"] == "premium" and "employee_id" not in machine
        assert api("me", m2m["access_token"]).status_code == 403
        assert (
            requests.get(
                ISS + "api/v2/clients", headers={"Authorization": "Bearer " + raw}, timeout=10
            ).status_code
            == 401
        )
        assert requests.get(ISS + "v1/organizations/lab/developers", timeout=10).status_code == 401
        print("PASS metadata change / M2M / scope and key restrictions", flush=True)
    finally:
        auth.users.update(uid, app_metadata=before.app_metadata, user_metadata=before.user_metadata)
        auth.clients.delete(c.client_id)
        apigee("DELETE", f"developers/{name}@example.test/apps/{name}")
        apigee("DELETE", f"apiproducts/{name}")
        apigee("DELETE", f"developers/{name}@example.test")
        apigee("DELETE", deployment)
        apigee("DELETE", f"apis/{name}")


if __name__ == "__main__":
    main()

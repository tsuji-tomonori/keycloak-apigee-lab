"""Provision an application with the Python SDK and standard Apigee v1 resource paths."""

import os
import secrets
from urllib.parse import quote

import requests
from auth0.authentication import GetToken
from auth0.management import Auth0

AUD = "https://hr.example.test"
CALLBACK = "http://localhost:4100/callback"


def management():
    domain = os.environ["AUTH0_DOMAIN"]
    auth = GetToken(domain, os.environ["AUTH0_CLIENT_ID"], os.environ["AUTH0_CLIENT_SECRET"])
    token = auth.client_credentials(audience=f"https://{domain}/api/v2/")
    return Auth0(tenant_domain=domain, token=token["access_token"])


def apigee(method, path, **kwargs):
    base = os.environ["APIGEE_BASE_URL"].rstrip("/")
    org = quote(os.environ["APIGEE_ORG"], safe="")
    resp = requests.request(
        method,
        f"{base}/v1/organizations/{org}/{path}",
        timeout=120,
        headers={"Authorization": "Bearer " + os.environ["APIGEE_TOKEN"]},
        **kwargs,
    )
    resp.raise_for_status()
    return resp.json()


def provision(auth, name, proxy="employee-api"):
    client = auth.clients.create(
        name=name,
        app_type="regular_web",
        callbacks=[CALLBACK],
        grant_types=["authorization_code", "client_credentials"],
        client_metadata={"system_code": "HR01", "tier": "standard"},
    )
    auth.client_grants.create(client_id=client.client_id, audience=AUD, scope=["employee:read"])
    email = name + "@example.test"
    apigee(
        "POST",
        "developers",
        json=dict(email=email, userName=name, firstName="Demo", lastName="Lab"),
    )
    apigee(
        "POST",
        "apiproducts",
        json=dict(
            name=name,
            displayName=name,
            approvalType="auto",
            environments=["test"],
            proxies=[proxy],
            apiResources=["/me"],
        ),
    )
    app = apigee(
        "POST",
        f"developers/{email}/apps",
        json=dict(
            name=name,
            apiProducts=[name],
            attributes=[{"name": "auth0_client_id", "value": client.client_id}],
        ),
    )
    return client, app["credentials"][0]["consumerKey"]


def local_only():
    if (os.getenv("AUTH0_DOMAIN"), os.getenv("APIGEE_BASE_URL"), os.getenv("APIGEE_ORG")) != (
        "localhost:4443",
        "https://localhost:4443",
        "lab",
    ):
        raise SystemExit("Demo writes are restricted to the lab. Use scripts/with_management.py.")


if __name__ == "__main__":
    local_only()
    name = "demo-" + secrets.token_hex(4)
    client, key = provision(management(), name)
    print("Created", name, "client_id", client.client_id)

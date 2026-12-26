"""Configure a dedicated in-memory Keycloak instance via its admin API."""

import os
import secrets
import textwrap

import httpx

from .common import ALL_CLIENTS, AUD, CLIENTS, HTTP, ISSUER, KC, PEOPLE, SAML, WEB
from .registrations import EXTRA

ATTRS = tuple(SAML)
ACS = ISSUER + "/broker/entra/endpoint"
SSO = "http://localhost:8180/realms/entra/protocol/saml"


def configure():
    auth = HTTP.post(
        KC + "/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": "admin",
            "password": os.getenv("ADMIN_PASSWORD", "local-admin-123"),
        },
    )
    token = auth.raise_for_status().json()["access_token"]
    with httpx.Client(
        base_url=KC + "/admin/realms/",
        timeout=45,
        trust_env=False,
        headers={"Authorization": "Bearer " + token},
    ) as admin:

        def call(method, path, body=None):
            r = admin.request(method, path, json=body)
            if r.is_error:
                raise RuntimeError(f"{method} {path} {r.status_code} {r.text[:400]}")
            return r.json() if r.content else None

        def post(path, body):
            return call("POST", path, body)

        def get(path):
            return call("GET", path)

        def key(realm):
            return next(
                k
                for k in get(realm + "/keys")["keys"]
                if k["algorithm"] == "RS256" and k["status"] == "ACTIVE"
            )

        for realm, label in [
            ("entra", "Entra ID 役 ｜ 社員ログイン"),
            ("auth0", "Auth0 役 ｜ 認可サーバー"),
        ]:
            if admin.get(realm).status_code == 200:
                if get(realm).get("attributes", {}).get("labOwner") != "phase1":
                    raise RuntimeError("Refusing to replace an unrelated realm")
                call("DELETE", realm)
            post(
                "",
                {
                    "realm": realm,
                    "enabled": True,
                    "displayName": label,
                    "sslRequired": "none",
                    "attributes": {"labOwner": "phase1"},
                    "accessTokenLifespan": 900,
                    "ssoSessionIdleTimeout": 900,
                    "internationalizationEnabled": True,
                    "supportedLocales": ["ja", "en"],
                    "defaultLocale": "ja",
                    "registrationAllowed": False,
                    "resetPasswordAllowed": False,
                    "editUsernameAllowed": False,
                },
            )
            profile = get(realm + "/users/profile")
            for a in ATTRS:
                profile["attributes"].append(
                    {
                        "name": a,
                        "displayName": a,
                        "permissions": {"view": ["admin", "user"], "edit": ["admin"]},
                        "multivalued": False,
                    }
                )
            call("PUT", realm + "/users/profile", profile)
        for person in PEOPLE:
            last, first = person["name"].split()
            user = person["username"]
            post(
                "entra/users",
                {
                    "username": user,
                    "firstName": first,
                    "lastName": last,
                    "email": user + "@example.test",
                    "enabled": True,
                    "emailVerified": True,
                    "attributes": {a: [str(person[a])] for a in ATTRS if a in person},
                    "credentials": [
                        {"type": "password", "value": "Lab-pass-123", "temporary": False}
                    ],
                },
            )

        broker_key = key("auth0")
        saml = []
        for a in (*ATTRS, "email", "firstName", "lastName"):
            saml.append(
                {
                    "name": a,
                    "protocol": "saml",
                    "protocolMapper": "saml-user-attribute-mapper"
                    if a in ATTRS
                    else "saml-user-property-mapper",
                    "config": {
                        "user.attribute": a,
                        "attribute.name": SAML.get(a, a),
                        "attribute.nameformat": "Basic",
                    },
                }
            )
        post(
            "entra/clients",
            {
                "clientId": ISSUER,
                "protocol": "saml",
                "enabled": True,
                "redirectUris": [ACS],
                "adminUrl": ACS,
                "baseUrl": ACS,
                "protocolMappers": saml,
                "attributes": {
                    "saml.assertion.signature": "true",
                    "saml.server.signature": "true",
                    "saml.client.signature": "true",
                    "saml.signing.certificate": broker_key["certificate"],
                    "saml.signature.algorithm": "RSA_SHA256",
                    "saml.force.post.binding": "true",
                    "saml_name_id_format": "username",
                    "saml_force_name_id_format": "true",
                    "saml_assertion_consumer_url_post": ACS,
                },
            },
        )
        post(
            "auth0/identity-provider/instances",
            {
                "alias": "entra",
                "providerId": "saml",
                "displayName": "社員アカウント",
                "enabled": True,
                "trustEmail": True,
                "storeToken": False,
                "firstBrokerLoginFlowAlias": "first broker login",
                "config": {
                    "entityId": ISSUER,
                    "singleSignOnServiceUrl": SSO,
                    "singleLogoutServiceUrl": SSO,
                    "postBindingLogout": "true",
                    "idpEntityId": "http://localhost:8180/realms/entra",
                    "nameIDPolicyFormat": "urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified",
                    "wantAuthnRequestsSigned": "true",
                    "signatureAlgorithm": "RSA_SHA256",
                    "validateSignature": "true",
                    "signingCertificate": key("entra")["certificate"],
                    "postBindingAuthnRequest": "true",
                    "postBindingResponse": "true",
                    "forceAuthn": "true",
                    "syncMode": "FORCE",
                    "allowCreate": "true",
                },
            },
        )
        for a in (*ATTRS, "email", "firstName", "lastName"):
            post(
                "auth0/identity-provider/instances/entra/mappers",
                {
                    "name": a,
                    "identityProviderAlias": "entra",
                    "identityProviderMapper": "saml-user-attribute-idp-mapper",
                    "config": {
                        "attribute.name": SAML.get(a, a),
                        "user.attribute": a,
                        "syncMode": "FORCE",
                    },
                },
            )
        maps = [
            {
                "name": a,
                "protocol": "openid-connect",
                "protocolMapper": "oidc-usermodel-attribute-mapper",
                "config": {
                    "user.attribute": a,
                    "claim.name": a,
                    "jsonType.label": "String",
                    "access.token.claim": "true",
                    "id.token.claim": "false",
                },
            }
            for a in ATTRS
        ]
        maps.append(
            {
                "name": "hr-audience",
                "protocol": "openid-connect",
                "protocolMapper": "oidc-audience-mapper",
                "config": {"included.custom.audience": AUD, "access.token.claim": "true"},
            }
        )
        post(
            "auth0/client-scopes",
            {
                "name": "employee:read",
                "protocol": "openid-connect",
                "attributes": {"include.in.token.scope": "true"},
            },
        )
        scope = next(s["id"] for s in get("auth0/client-scopes") if s["name"] == "employee:read")
        client_secrets = {c: secrets.token_urlsafe(32) for c in EXTRA}
        for client in ALL_CLIENTS:
            is_demo = client in CLIENTS
            callback = WEB + "/callback" if is_demo else EXTRA[client]["callback_url"]
            origin = "/".join(callback.split("/")[:3])
            credentials = (
                {}
                if is_demo
                else {"secret": client_secrets[client], "clientAuthenticatorType": "client-secret"}
            )
            post(
                "auth0/clients",
                {
                    "clientId": client,
                    "protocol": "openid-connect",
                    "enabled": True,
                    "publicClient": is_demo,
                    **credentials,
                    "standardFlowEnabled": True,
                    "fullScopeAllowed": False,
                    "directAccessGrantsEnabled": False,
                    "implicitFlowEnabled": False,
                    "redirectUris": [callback],
                    "protocolMappers": maps,
                    "attributes": {
                        "pkce.code.challenge.method": "S256",
                        "post.logout.redirect.uris": origin + "/",
                    },
                },
            )
            cid = get("auth0/clients?clientId=" + client)[0]["id"]
            call("PUT", f"auth0/clients/{cid}/optional-client-scopes/{scope}")
        public = (
            "-----BEGIN PUBLIC KEY-----\n"
            + textwrap.fill(broker_key["publicKey"], 64)
            + "\n-----END PUBLIC KEY-----\n"
        )
        return public, client_secrets


def manage_client(record, operation):
    """Provision the OIDC client through Keycloak's admin API, preserving its secret on PATCH."""
    response = HTTP.post(
        KC + "/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": "admin",
            "password": os.getenv("ADMIN_PASSWORD", "local-admin-123"),
        },
    )
    auth = response.raise_for_status().json()["access_token"]
    with httpx.Client(
        base_url=KC + "/admin/realms/auth0/",
        headers={"Authorization": "Bearer " + auth},
        trust_env=False,
        timeout=30,
    ) as admin:
        name = record["client_id"]
        if operation == "delete":
            admin.delete("clients/" + record["_id"]).raise_for_status()
            return
        if operation == "create":
            base = (
                admin.get("clients", params={"clientId": CLIENTS[0]}).raise_for_status().json()[0]
            )
            maps = (
                admin.get("clients/" + base["id"] + "/protocol-mappers/models")
                .raise_for_status()
                .json()
            )
            for m in maps:
                m.pop("id", None)
            obj = {
                "clientId": name,
                "protocol": "openid-connect",
                "enabled": True,
                "fullScopeAllowed": False,
                "directAccessGrantsEnabled": False,
                "implicitFlowEnabled": False,
                "protocolMappers": maps,
                "attributes": {
                    "pkce.code.challenge.method": "S256",
                    "exclude.issuer.from.auth.response": "true",
                },
            }
        else:
            obj = admin.get("clients/" + record["_id"]).raise_for_status().json()
        obj.update(
            {
                "name": record["name"],
                "redirectUris": record["callbacks"],
                "standardFlowEnabled": "authorization_code" in record["grant_types"],
                "serviceAccountsEnabled": "client_credentials" in record["grant_types"],
                "publicClient": False,
                "clientAuthenticatorType": "client-secret",
                "secret": record["client_secret"],
            }
        )
        if operation == "create":
            r = admin.post("clients", json=obj)
            r.raise_for_status()
            record["_id"] = r.headers["location"].split("/")[-1]
            scopes = admin.get("client-scopes").raise_for_status().json()
            scope = next(x["id"] for x in scopes if x["name"] == "employee:read")
            admin.put(f"clients/{record['_id']}/optional-client-scopes/{scope}").raise_for_status()
        else:
            admin.put("clients/" + record["_id"], json=obj).raise_for_status()

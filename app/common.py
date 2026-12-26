"""Shared settings. Only the two local providers are trusted."""

import json
import os
import re
from pathlib import Path

import httpx
import jwt

from .registrations import EXTRA

ROOT = Path(__file__).resolve().parents[1]
KC = os.getenv("KC", "http://identity:8180")
ISSUER = "http://localhost:8180/realms/auth0"
WEB = "http://localhost:3000"
AUD = "https://hr.example.test"
CLIENTS = ("hr-portal", "profile-portal")
ALL_CLIENTS = (*CLIENTS, *EXTRA)
GATE = os.getenv("GATE", "http://apigee:8998")
PEOPLE = json.loads((ROOT / "config/people.json").read_text("utf-8"))
HTTP = httpx.Client(timeout=20, trust_env=False)


def verify(token, public, issuer=ISSUER):
    claims = jwt.decode(
        token,
        public,
        algorithms=["RS256"],
        audience=AUD,
        issuer=issuer,
        options={"require": ["exp", "iat", "sub", "azp", "iss", "aud"]},
    )
    if (issuer == ISSUER and claims["azp"] not in ALL_CLIENTS) or claims.get("typ") != "Bearer":
        raise jwt.InvalidTokenError("unexpected token type or client")
    return claims


SAML = json.loads((ROOT / "config/saml.json").read_text("utf-8"))
if (
    not {"employee_id", "department_code", "job_title"} <= SAML.keys()
    or len(set(SAML.values())) != len(SAML)
    or any(
        not re.fullmatch("[a-z][a-z0-9_]{0,49}", a)
        or a
        in (
            "iss",
            "aud",
            "azp",
            "client_id",
            "exp",
            "iat",
            "nbf",
            "sub",
            "nonce",
            "sid",
            "jti",
            "roles",
            "scope",
            "typ",
            "email",
            "name",
            "username",
            "app_metadata",
            "user_metadata",
            "realm_access",
            "resource_access",
            "preferred_username",
            "acr",
            "auth_time",
            "email_verified",
            "groups",
            "permissions",
            "authorization",
            "cnf",
            "act",
            "amr",
            "at_hash",
            "org_id",
        )
        or not isinstance(wire, str)
        or not wire
        or wire in ("email", "firstName", "lastName")
        for a, wire in SAML.items()
    )
):
    raise ValueError("Invalid SAML mapping")

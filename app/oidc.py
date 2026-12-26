"""The browser carries only the code, state and opaque session ID."""

import base64
import hashlib
import secrets
from urllib.parse import urlencode

from .common import HTTP, ISSUER, KC, WEB, verify


def authorize(client, scope=True):
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().strip("=")
    )
    state = secrets.token_urlsafe(32)
    params = {
        "client_id": client,
        "redirect_uri": WEB + "/callback",
        "response_type": "code",
        "state": state,
        "scope": "openid employee:read" if scope else "openid",
        "kc_idp_hint": "entra",
        "prompt": "login",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return ISSUER + "/protocol/openid-connect/auth?" + urlencode(params), state, verifier


def exchange(client, code, verifier, public):
    r = HTTP.post(
        KC + "/realms/auth0/protocol/openid-connect/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client,
            "redirect_uri": WEB + "/callback",
            "code": code,
            "code_verifier": verifier,
        },
    )
    token = r.raise_for_status().json()["access_token"]
    claims = verify(token, public)
    if claims["azp"] != client:
        raise ValueError("Wrong client")
    return token, claims, r.json()["id_token"]

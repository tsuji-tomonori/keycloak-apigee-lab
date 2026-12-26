"""Choose one complete profile. The host application owns these settings."""

import ipaddress
from dataclasses import dataclass, field
from urllib.parse import urlsplit


def web_url(value):
    url = urlsplit(value)
    host = (url.hostname or "").lower().rstrip(".")
    if (
        url.scheme != "https"
        or not host
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or "\\" in value
        or any(c.isspace() for c in value)
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".test", ".invalid", ".example.com"))
        or "." not in host
        or host == "example.com"
    ):
        raise ValueError("Production requires real HTTPS endpoints")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return
    raise ValueError("Production requires a DNS host")


@dataclass(frozen=True)
class Settings:
    env: str
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    callback: str
    audience: str
    api: str
    key: str = field(repr=False)
    session_key: str = field(repr=False)

    @property
    def discovery(self):
        return self.issuer.rstrip("/") + "/.well-known/openid-configuration"

    @property
    def authorize_params(self):
        if self.env == "production":
            return {"audience": self.audience}
        return {"kc_idp_hint": "entra", "prompt": "login"}


def load(env):
    import secrets

    name = env.get("APP_ENV")
    if name not in ("local", "ci", "production"):
        raise ValueError("Set APP_ENV to local, ci, or production")
    prod = name == "production"
    if prod and env.get("GITHUB_ACTIONS") == "true":
        raise ValueError("This test workflow must never use production")
    prefix = "PROD_" if prod else ""

    def need(k):
        v = env.get(prefix + k, "")
        if not v.strip() or v.startswith("REPLACE_") or not v.isprintable() or v != v.strip():
            raise ValueError("Missing or invalid " + prefix + k)
        return v

    result = Settings(
        name,
        need("OIDC_ISSUER"),
        need("OIDC_CLIENT_ID"),
        need("OIDC_CLIENT_SECRET"),
        need("OIDC_REDIRECT_URI"),
        need("OIDC_AUDIENCE"),
        need("API_BASE_URL").rstrip("/"),
        need("APIGEE_API_KEY"),
        need("SESSION_KEY") if prod else secrets.token_urlsafe(40),
    )
    if prod:
        for url in (result.issuer, result.callback, result.api):
            web_url(url)
        if (
            not result.issuer.endswith("/")
            or urlsplit(result.issuer).path != "/"
            or urlsplit(result.callback).path != "/callback"
            or len(result.session_key) < 32
        ):
            raise ValueError(
                "Check Auth0 issuer trailing slash, callback path and session key length"
            )
    elif (
        result.issuer != "http://localhost:8180/realms/auth0"
        or result.api != "http://localhost:8888/hr"
        or result.callback != "http://localhost:3100/callback"
        or result.audience != "https://hr.example.test"
    ):
        raise ValueError("Unexpected endpoint for the local sample")
    return result

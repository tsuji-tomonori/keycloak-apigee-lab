"""Headless HTTP test of the signed SAML form posts and PKCE redirect flow."""

from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from .common import CLIENTS, GATE, HTTP, KC, WEB
from .oidc import authorize, exchange


class Form(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.params = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and not self.action:
            self.action = a.get("action")
        if tag == "input" and a.get("name"):
            self.params[a["name"]] = a.get("value", "")


def login(public, username="user02", client="hr-portal", scope=True):
    url, state, verifier = authorize(client, scope)
    data = None
    saml_sent = False
    with httpx.Client(timeout=30, trust_env=False) as browser:
        for _ in range(18):
            parsed = urlsplit(url)
            if url.startswith(WEB + "/callback?"):
                q = parse_qs(parsed.query)
                if q.get("state") != [state] or not saml_sent or "code" not in q:
                    raise RuntimeError("SAML login did not complete")
                return exchange(client, q["code"][0], verifier, public)[:2]
            if parsed.netloc != "localhost:8180" or not parsed.path.startswith("/realms/"):
                raise RuntimeError("Unexpected login redirect")
            # Reach the same local host from Compose. httpx does not implement
            # Chromium's Secure-cookie exception for localhost over HTTP.
            internal = KC + parsed.path + ("?" + parsed.query if parsed.query else "")
            r = browser.post(internal, data=data) if data is not None else browser.get(internal)
            for cookie in browser.cookies.jar:
                cookie.secure = False
            data = None
            if r.is_redirect:
                url = urljoin(url, r.headers["location"])
                continue
            r.raise_for_status()
            f = Form()
            f.feed(r.text)
            data = f.params
            if "password" in data and parsed.path.startswith("/realms/entra/"):
                data.update(username=username, password="Lab-pass-123")
            elif "SAMLResponse" in data:
                saml_sent = True
            elif "SAMLRequest" not in data:
                raise RuntimeError("Unexpected form on " + parsed.path)
            url = urljoin(url, f.action)
    raise RuntimeError("Too many redirects")


def check(token, key, path, status, reason=None):
    r = HTTP.get(
        GATE + "/hr/" + path, headers={"Authorization": "Bearer " + token, "x-api-key": key}
    )
    if r.status_code != status or (reason and reason not in r.text):
        raise RuntimeError(f"{path} expected {status} {reason}, got HTTP {r.status_code}")
    return r.json()


def smoke(public, keys):
    token, c = login(public)
    if (c.get("employee_id"), c.get("department_code"), c.get("job_title")) != (
        "E002",
        "D001",
        "課長",
    ):
        raise RuntimeError("SAML attributes were not mapped")
    key = keys[CLIENTS[0]]
    if check(token, key, "me", 200).get("employee_id") != "E002":
        raise RuntimeError("Unexpected backend response")
    check(token, key, "employees/E001", 200)
    check(token, key, "employees/E004", 403, "OtherDepartment")
    check(token, keys[CLIENTS[1]], "me", 403, "DenyClient")

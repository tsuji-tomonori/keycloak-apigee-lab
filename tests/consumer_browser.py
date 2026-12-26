"""End-to-end test of the external application, never aimed at Auth0."""

import json
import os
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright


def run():
    env = os.environ["APP_ENV"]
    if env not in ("ci", "local"):
        raise RuntimeError("Local lab only")
    with sync_playwright() as pw:
        options = {}
        if os.getenv("LAB_CHROME"):
            options["executable_path"] = os.environ["LAB_CHROME"]
        with pw.chromium.launch(**options) as browser:
            p = browser.new_page()
            allowed = {"localhost:3100", "localhost:8180"}

            def route(req):
                u = urlsplit(req.request.url)
                if u.scheme == "http" and u.netloc in allowed:
                    req.continue_()
                else:
                    req.abort()

            p.route("**/*", route)
            p.goto("http://localhost:3100/")
            with p.expect_request("**/protocol/openid-connect/auth?*") as auth:
                p.locator("a").click()
            params = parse_qs(urlsplit(auth.value.url).query)
            assert params["client_id"] == [os.environ.get("OIDC_CLIENT_ID", "demo-bff")]
            assert params["code_challenge_method"] == ["S256"]
            assert all(key in params for key in ["state", "nonce", "code_challenge"])
            p.locator("#username").fill("user02")
            p.locator("#password").fill("Lab-pass-123")
            p.locator("#kc-login").click()
            p.wait_for_url("http://localhost:3100/result", timeout=20000)
            data = json.loads(p.locator("body").inner_text())
            assert data == {
                "environment": env,
                "employee": {
                    "employee_id": "E002",
                    "department_code": "D001",
                    "job_title": "課長",
                    "azp": params["client_id"][0],
                },
            }
            print(
                "PASS external BFF",
                env,
                params["client_id"][0],
                "SAML -> OIDC + S256 -> Apigee -> /me",
            )


if __name__ == "__main__":
    run()

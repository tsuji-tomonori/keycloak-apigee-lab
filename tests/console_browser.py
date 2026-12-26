"""Console acceptance test against Compose. No browser access to management credentials."""

import json
import os
import secrets

from playwright.sync_api import expect, sync_playwright

ROOT = "http://localhost:3000"
NAME = "browser-" + secrets.token_hex(4)
NS = "https://hr.example.test/"


def run(p):
    p.set_default_timeout(45000)
    problems = []
    p.on("pageerror", lambda error: problems.append(str(error)))
    assert p.request.post(ROOT + "/console/state").status == 403
    p.goto(ROOT + "/")
    p.locator(".manage").click()
    expect(p.locator("#add")).to_be_visible()
    state = p.request.post(ROOT + "/console/state", headers={"Origin": ROOT, "X-Lab": "1"}).text()
    assert all(k not in state for k in ("client_secret", "consumerKey", "access_token"))

    def go(key):
        p.locator('nav a[href="#' + key + '"]').click()

    def save():
        p.locator("#save").click()
        p.wait_for_selector("#editor", state="hidden", timeout=90000)

    def send(status):
        with p.expect_response(lambda r: r.url.endswith("/console/call")) as request:
            p.locator("#send").click()
        assert request.value.json()["status"] == status
        expect(p.locator("#status")).to_have_text("HTTP " + str(status))

    go("saml")
    expect(p.locator("#rows")).to_contain_text("urn:example:hr:cost-center")
    go("clients")
    p.locator("#add").click()
    p.locator("#f-name").fill(NAME)
    p.locator("#f-product").select_option("hr-read")
    save()
    expect(p.locator("#rows")).to_contain_text(NAME, timeout=15000)
    go("test")
    p.locator("#login").click()
    p.locator("#username").fill("user02")
    p.locator("#password").fill("Lab-pass-123")
    p.locator("#kc-login").click()
    expect(p.locator("#claims")).to_contain_text("E002", timeout=45000)
    access = json.loads(p.locator("#claims").inner_text())
    assert access[NS + "tier"] == "standard" and access[NS + "cost_center"] == "CC-01"
    p.locator("#idtoken").click()
    assert json.loads(p.locator("#claims").inner_text())[NS + "language"] == "ja"
    send(200)
    p.locator("#path").select_option("/employees/E004")
    send(403)
    p.locator("#mode").select_option("invalid")
    send(401)
    go("clients")
    p.get_by_role("button", name=NAME, exact=True).click()
    p.locator("#f-meta").fill('{"tier":"premium","system_code":"HR01"}')
    save()
    expect(p.locator("#rows")).to_contain_text("premium", timeout=15000)
    go("test")
    expect(p.locator("#claims")).to_contain_text("standard")
    p.locator("#machine").click()
    expect(p.locator("#claims")).to_contain_text("premium", timeout=20000)
    p.locator("#mode").select_option("normal")
    send(403)
    p.locator("#clear").click()
    expect(p.locator("#send")).to_be_disabled()
    # Build a second route and a separate developer through the console.
    for key, fields in [
        ("proxies", {"base": "/" + NAME}),
        ("products", {"proxy": NAME}),
        ("developers", {"email": NAME + "@example.test", "first": "Test", "last": "Local"}),
        ("apps", {"email": NAME + "@example.test", "product": NAME}),
    ]:
        go(key)
        p.locator("#add").click()
        p.locator("#f-name").fill(NAME)
        for field, value in fields.items():
            element = p.locator("#f-" + field)
            if element.evaluate("e=>e.tagName") == "SELECT":
                element.select_option(value)
            else:
                element.fill(value)
        save()
        expect(p.locator("#rows")).to_contain_text(NAME, timeout=15000)
    p.set_viewport_size({"width": 375, "height": 780})
    for page in ["users", "clients", "apps", "saml", "test"]:
        go(page)
        assert p.evaluate("document.documentElement.scrollWidth") <= 375
    assert not problems, problems
    print("PASS console, SAML, token isolation, client metadata, M2M and Apigee 200/403/401")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=os.getenv("LAB_CHROME"))
        try:
            run(browser.new_page(viewport={"width": 1260, "height": 840}))
        finally:
            browser.close()

"""Optional. Run on the host after installing Playwright and Chromium."""

import os

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True, executable_path=os.getenv("LAB_CHROME"))
    p = b.new_page(viewport={"width": 1160, "height": 830})
    p.set_default_timeout(25000)
    p.on("pageerror", lambda e: print(str(e)))

    def signin(user, client="hr-portal", scope=True):
        p.goto("http://localhost:3000/")
        p.locator("#client").select_option(client)
        p.locator("#scope").set_checked(scope)
        p.locator("#login").click()
        p.locator("#username").fill(user)
        p.locator("#password").fill("Lab-pass-123")
        p.locator("#kc-login").click()
        p.wait_for_selector("#lab:visible")
        p.locator("#http").filter(has_text="HTTP").wait_for()
        assert "E0" + user[-2:] in p.locator("#who").inner_text()
        print(
            user,
            client,
            scope,
            p.locator("#who").inner_text(),
            p.locator("#http").inner_text(),
            p.locator("#body").inner_text()[:120],
            flush=True,
        )
        assert p.locator("#http").inner_text() == ("HTTP 200" if scope else "HTTP 403")

    def check(path, mode, status):
        p.locator("#path").select_option(path)
        p.locator("#mode").select_option(mode)
        with p.expect_response(lambda r: "/call?" in r.url) as r:
            p.locator("#send").click()
        print(path, mode, r.value.status, r.value.text()[:120], flush=True)
        assert r.value.status == status
        p.locator("#send:enabled").wait_for()

    def change():
        p.locator("#leave").click()
        p.wait_for_selector("#start:visible")

    try:
        p.goto("http://localhost:3000/")
        p.wait_for_selector("#login:enabled")
        signin("user02")
        check("employees/E001", "normal", 200)
        check("employees/E004", "normal", 403)
        check("me", "other", 403)
        check("me", "invalid", 401)
        check("me", "missing", 401)
        change()
        signin("user01")
        check("employees/E002", "normal", 403)
        change()
        signin("user04", "profile-portal")
        check("employees/E004", "normal", 401)
        change()
        signin("user03", scope=False)
        change()
        p.set_viewport_size({"width": 375, "height": 790})
        signin("user05")
        check("employees/E005", "normal", 200)
        assert p.evaluate("document.documentElement.scrollWidth") <= 375
        print("PASS")
    except Exception:
        print(p.url.split("?")[0], p.locator("body").inner_text()[:450])
        raise
    finally:
        b.close()

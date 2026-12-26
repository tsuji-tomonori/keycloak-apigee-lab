"""Run against the live Compose network with docker compose exec web python -m tests.integration."""

import textwrap

from app.common import CLIENTS, GATE, HTTP, KC, PEOPLE
from app.gateway import BASE, keys
from app.smoke import check, login


def run():
    apps = keys()
    raw = HTTP.get(KC + "/realms/auth0").raise_for_status().json()["public_key"]
    public = (
        "-----BEGIN PUBLIC KEY-----\n" + textwrap.fill(raw, 64) + "\n-----END PUBLIC KEY-----\n"
    )
    products = {i["name"] for i in HTTP.get(BASE + "/test/products").raise_for_status().json()}
    assert {"hr-read", "profile-read"} <= products
    assert any(
        p["application"] == "employee-api"
        for p in HTTP.get(BASE + "/tree").raise_for_status().json()
    )
    key = apps[CLIENTS[0]]
    matrix = ["YNNNN", "YYYNN", "YYYNN", "NNNYY", "NNNNY"]
    count = 0
    for actor, expected in zip(PEOPLE, matrix, strict=True):
        token, claims = login(public, actor["username"])
        assert claims["azp"] == CLIENTS[0]
        result = check(token, key, "me", 200)
        for k in ["employee_id", "department_code", "job_title"]:
            assert claims[k] == actor[k] == result[k]
        count += 1
        for target, allow in zip(PEOPLE, expected, strict=True):
            eid = target["employee_id"]
            row = check(token, key, "employees/" + eid, 200 if allow == "Y" else 403)
            if allow == "Y":
                assert row["employee_id"] == eid and row["name"] == target["name"]
            else:
                assert row["detail"] in ("ManagerRequired", "OtherDepartment")
            count += 1
        print(actor["username"], expected, "PASS")
    check(token, apps[CLIENTS[1]], "me", 403, "DenyClient")
    check(token, "invalid", "me", 401, "InvalidApiKey")
    assert HTTP.get(GATE + "/hr/me", headers={"x-api-key": key}).status_code == 401
    assert (
        HTTP.get(GATE + "/hr/me", headers={"Authorization": "Bearer " + token}).status_code == 401
    )
    check("not-a-token", key, "me", 401)
    no_scope, _ = login(public, scope=False)
    check(no_scope, key, "me", 403, "DenyScope")
    profile, _ = login(public, client=CLIENTS[1])
    check(profile, apps[CLIENTS[1]], "me", 200)
    check(profile, apps[CLIENTS[1]], "employees/E002", 401, "InvalidApiKeyForGivenResource")
    print("PASS", count + 8, "API requests via Apigee")


if __name__ == "__main__":
    run()

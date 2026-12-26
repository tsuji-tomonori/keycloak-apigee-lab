"""Authorization depends on verified access-token claims and the target record."""

import os

import httpx
import jwt
from fastapi import FastAPI, HTTPException, Request

from .common import HTTP, ISSUER, KC, PEOPLE, verify

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
keys = {}


def actor(request):
    raw = request.headers.get("authorization", "")
    if not raw.startswith("Bearer "):
        raise HTTPException(401, "MissingBearer")
    token = raw[7:]
    try:
        kid = jwt.get_unverified_header(token)["kid"]
        iss = jwt.decode(token, options={"verify_signature": False})["iss"]
        endpoint = {
            ISSUER: KC + "/realms/auth0/protocol/openid-connect/certs",
            "https://localhost:4443/": os.getenv("LOCAL_JWKS", "http://web:3000/lab-jwks"),
        }[iss]
        if (iss, kid) not in keys:
            response = HTTP.get(endpoint)
            jwks = response.raise_for_status().json()["keys"]
            refreshed = {
                (iss, k["kid"]): jwt.PyJWK.from_dict(k).key
                for k in jwks
                if k.get("alg") == "RS256" and k.get("use") == "sig"
            }

            keys.update(refreshed)
        user = verify(token, keys[iss, kid], iss)
    except httpx.HTTPError:
        raise HTTPException(503, "KeyProviderUnavailable")
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise HTTPException(401, "InvalidToken")
    if "employee:read" not in user.get("scope", "").split():
        raise HTTPException(403, "MissingScope")
    if (
        user.get("department_code") not in ("D001", "D002")
        or user.get("job_title") not in ("一般社員", "課長", "部長")
        or not isinstance(user.get("employee_id"), str)
        or not user["employee_id"]
    ):
        raise HTTPException(403, "MissingClaims")
    return user


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/me")
def me(request: Request):
    user = actor(request)
    return {k: user[k] for k in ("employee_id", "department_code", "job_title", "azp")}


@app.get("/employees/{employee_id}")
def employee(employee_id: str, request: Request):
    user = actor(request)
    target = next((p for p in PEOPLE if p["employee_id"] == employee_id), None)
    if target is None:
        raise HTTPException(404, "NotFound")
    if user["employee_id"] != employee_id:
        if user["department_code"] != target["department_code"]:
            raise HTTPException(403, "OtherDepartment")
        if user["job_title"] not in ("課長", "部長"):
            raise HTTPException(403, "ManagerRequired")
    return {
        k: target[k] for k in ("employee_id", "name", "department_code", "department", "job_title")
    }

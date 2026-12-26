"""No network. Ensure local/CI and production cannot silently cross over."""

import json
import tempfile
import unittest
from pathlib import Path

from app.registrations import read_clients
from examples.consumer.settings import load

LOCAL = {
    "OIDC_ISSUER": "http://localhost:8180/realms/auth0",
    "OIDC_CLIENT_ID": "demo-bff",
    "OIDC_CLIENT_SECRET": "fake-local",
    "OIDC_REDIRECT_URI": "http://localhost:3100/callback",
    "OIDC_AUDIENCE": "https://hr.example.test",
    "API_BASE_URL": "http://localhost:8888/hr",
    "APIGEE_API_KEY": "fake-key",
}
PROD = {
    "PROD_OIDC_ISSUER": "https://login.example.org/",
    "PROD_OIDC_CLIENT_ID": "different",
    "PROD_OIDC_CLIENT_SECRET": "fake-prod",
    "PROD_OIDC_REDIRECT_URI": "https://client.example.org/callback",
    "PROD_OIDC_AUDIENCE": "https://service.example.org",
    "PROD_API_BASE_URL": "https://api.example.org/hr",
    "PROD_APIGEE_API_KEY": "fake-prod-key",
    "PROD_SESSION_KEY": "s" * 40,
}


class Profiles(unittest.TestCase):
    def test_local_ci(self):
        for name in ("local", "ci"):
            c = load({**LOCAL, **PROD, "APP_ENV": name})
            self.assertEqual(c.api, LOCAL["API_BASE_URL"])
            self.assertEqual(c.client_id, "demo-bff")
            self.assertNotIn("audience", c.authorize_params)
            self.assertNotIn("fake-key", repr(c))

    def test_auth0(self):
        c = load({**PROD, **LOCAL, "APP_ENV": "production"})
        self.assertEqual(c.api, PROD["PROD_API_BASE_URL"])
        self.assertEqual(c.discovery, "https://login.example.org/.well-known/openid-configuration")
        self.assertEqual(c.authorize_params, {"audience": "https://service.example.org"})
        self.assertNotIn("fake-prod", repr(c))

    def test_no_default(self):
        for name in ("", "prod", "development", "CI"):
            with self.assertRaises(ValueError):
                load({**LOCAL, **PROD, "APP_ENV": name})

    def test_missing_production_settings(self):
        for key in PROD:
            values = {**PROD, **LOCAL, "APP_ENV": "production"}
            del values[key]
            with self.assertRaises(ValueError):
                load(values)

    def test_mixed_hosts(self):
        for k in ("API_BASE_URL", "OIDC_ISSUER", "OIDC_REDIRECT_URI"):
            with self.assertRaises(ValueError):
                load({**PROD, "APP_ENV": "production", "PROD_" + k: LOCAL[k]})
            with self.assertRaises(ValueError):
                load({**LOCAL, "APP_ENV": "ci", k: PROD["PROD_" + k]})

    def test_ci_rejects_production(self):
        with self.assertRaises(ValueError):
            load({**PROD, "APP_ENV": "production", "GITHUB_ACTIONS": "true"})

    def test_clients(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "clients.json"
            entry = {
                "client_id": "my-app",
                "callback_url": "http://localhost:4111/callback",
                "product": "profile-read",
            }
            p.write_text(json.dumps([entry]))
            self.assertIn("my-app", read_clients(p))
            for bad in [
                [entry, entry],
                [dict(entry, product="bad")],
                [dict(entry, callback_url="https://other.invalid/cb")],
                [dict(entry, client_id="hr-portal")],
            ]:
                p.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    read_clients(p)

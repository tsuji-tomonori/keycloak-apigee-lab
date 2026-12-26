"""Additional applications are confidential localhost clients for this lab only."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit


def read_clients(path):
    result = {}
    for item in json.loads(path.read_text("utf-8")):
        name = item["client_id"]
        callback = item["callback_url"]
        uri = urlsplit(callback)
        if (
            not re.fullmatch("[a-z][a-z0-9-]{1,44}", name)
            or name in ("hr-portal", "profile-portal", "local-provisioner")
            or name in result
        ):
            raise ValueError("Invalid or duplicate client_id")
        if (
            not re.fullmatch(r"http://localhost:[1-9][0-9]{0,4}/[a-zA-Z0-9_/-]+", callback)
            or uri.port in (8180, 8888, 3000, 4443)
            or ".." in uri.path
            or any(c["callback_url"] == callback for c in result.values())
        ):
            raise ValueError("Use a unique http://localhost:PORT/path callback")
        if item["product"] not in ("hr-read", "profile-read"):
            raise ValueError("Unknown product")
        result[name] = item
    return result


EXTRA = read_clients(Path(__file__).resolve().parents[1] / "clients.json")

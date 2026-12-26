"""Give only the child process the local, disposable management credentials."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def invoke(data, command):
    if (data["AUTH0_DOMAIN"], data["APIGEE_BASE_URL"], data["APIGEE_ORG"]) != (
        "localhost:4443",
        "https://localhost:4443",
        "lab",
    ):
        raise SystemExit("Unexpected management endpoint")
    with tempfile.TemporaryDirectory() as directory:
        pem = Path(directory) / "localhost.pem"
        pem.write_text(data["cert"])
        env = os.environ.copy()
        for name in (
            "AUTH0_DOMAIN",
            "AUTH0_CLIENT_ID",
            "AUTH0_CLIENT_SECRET",
            "APIGEE_BASE_URL",
            "APIGEE_ORG",
            "APIGEE_TOKEN",
        ):
            env[name] = data[name]
        if env.get("GITHUB_ACTIONS"):
            for name in ("AUTH0_CLIENT_SECRET", "APIGEE_TOKEN"):
                print("::add-mask::" + env[name], flush=True)
        env.update(
            REQUESTS_CA_BUNDLE=str(pem),
            SSL_CERT_FILE=str(pem),
            NO_PROXY="localhost,127.0.0.1",
            no_proxy="localhost,127.0.0.1",
        )
        return subprocess.run(command, env=env).returncode


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] != "--":
        sys.exit("Usage: python scripts/with_management.py -- python -m examples.provision")
    raw = subprocess.check_output(
        [
            "docker",
            "compose",
            "-f",
            str(ROOT / "compose.yaml"),
            "exec",
            "-T",
            "web",
            "cat",
            "/tmp/lab-management.json",
        ],
        cwd=ROOT,
    )
    sys.exit(invoke(json.loads(raw), sys.argv[2:]))

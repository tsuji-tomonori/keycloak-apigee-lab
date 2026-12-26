"""Inject only the selected lab credentials into a local process or the current CI job."""

import argparse
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {
    "OIDC_ISSUER",
    "OIDC_CLIENT_ID",
    "OIDC_CLIENT_SECRET",
    "OIDC_REDIRECT_URI",
    "OIDC_AUDIENCE",
    "API_BASE_URL",
    "APIGEE_API_KEY",
}


def read_config(client):
    cmd = [
        "docker",
        "compose",
        "-f",
        str(ROOT / "compose.yaml"),
        "exec",
        "-T",
        "web",
        "python",
        "-m",
        "app.consumer_config",
        client,
    ]
    raw = subprocess.check_output(cmd, cwd=ROOT, text=True)
    env = json.loads(raw)
    if set(env) != FIELDS or any(
        not isinstance(v, str) or not v or not v.isprintable() for v in env.values()
    ):
        raise SystemExit("Invalid lab configuration")
    if env["OIDC_CLIENT_ID"] != client:
        raise SystemExit("Wrong lab client")
    return env


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--client", default="demo-bff")
    parser.add_argument("--github-env", action="store_true")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    values = read_config(args.client)
    if args.github_env:
        if os.environ.get("GITHUB_ACTIONS") != "true" or args.command:
            raise SystemExit("Use --github-env only in Actions, without a child command")
        for k in ("APIGEE_API_KEY", "OIDC_CLIENT_SECRET"):
            print("::add-mask::" + values[k].replace("%", "%25"), flush=True)
        with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as out:
            for k, v in {"APP_ENV": "ci", **values}.items():
                print(f"{k}={v}", file=out)
        return
    cmd = args.command
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise SystemExit("Usage: python scripts/with_lab.py -- COMMAND [ARGS]")
    child_env = {k: v for k, v in os.environ.items() if not k.startswith("PROD_")}
    child_env.update(values, APP_ENV="local")
    os.execvpe(cmd[0], cmd, child_env)


if __name__ == "__main__":
    main()

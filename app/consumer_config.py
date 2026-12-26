"""Transport per-app test credentials only via a private pipe to the host helper."""

import json
import sys
from pathlib import Path

import httpx


def main():
    if sys.stdout.isatty():
        raise SystemExit("Use scripts/with_lab.py instead of displaying credentials")
    with httpx.Client(trust_env=False) as client:
        client.get("http://localhost:3000/health").raise_for_status()
    profiles = json.loads(Path("/tmp/consumer-config.json").read_text("utf-8"))
    if len(sys.argv) != 2 or sys.argv[1] not in profiles:
        raise SystemExit("Select a client_id listed in clients.json")
    print(json.dumps(profiles[sys.argv[1]]))


if __name__ == "__main__":
    main()

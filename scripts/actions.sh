#!/usr/bin/env bash
set -euo pipefail
cd "$GITHUB_ACTION_PATH"
export COMPOSE_PROJECT_NAME="kcalab-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
export LAB_CLIENTS_PATH="$PWD/clients.json"
case "$OPERATION" in
  up)
    if [[ -n "$LAB_FILE" ]]; then
      candidate="$(realpath -e "$GITHUB_WORKSPACE/$LAB_FILE")"
      [[ "$candidate" == "$GITHUB_WORKSPACE/"*.json && -f "$candidate" ]] || exit 2
      export LAB_CLIENTS_PATH="$candidate"
    fi
    docker compose config -q
    if ! docker compose up --wait --wait-timeout 480 --build; then
      docker compose ps -a
      docker compose logs --tail=30 web
      exit 1
    fi
    python3 scripts/with_lab.py --client "$LAB_CLIENT" --github-env
    ;;
  down)
    docker compose down --volumes --remove-orphans
    ;;
  *) echo "Expected operation up or down" >&2; exit 2 ;;
esac

#!/usr/bin/env bash
# ./local.sh up|down|logs|cron [aws|gcp|azure]
set -euo pipefail
cd "$(dirname "$0")"
cmd=${1:-up}; cloud=${2:-${CLOUD:-aws}}
case "$cloud" in aws|gcp|azure) ;; *) echo "cloud must be aws|gcp|azure" >&2; exit 2;; esac
export CLOUD=$cloud COMPOSE_PROJECT_NAME="refapp-$cloud"
dc() { docker compose --profile "$cloud" "$@"; }
case "$cmd" in
  up)   dc up -d --build && echo "api: http://localhost:8080  (status: http://localhost:8080/status)";;
  down) dc --profile cron down -v --remove-orphans;;
  logs) dc logs -f api worker;;
  cron) docker compose --profile "$cloud" --profile cron run --rm cron;;
  *) echo "usage: $0 up|down|logs|cron [aws|gcp|azure]" >&2; exit 2;;
esac

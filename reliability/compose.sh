#!/usr/bin/env bash
# docker compose with the fault overlay applied. Example: reliability/compose.sh ps
cd "$(dirname "$0")/.." || exit 1
exec docker compose -f docker-compose.yml -f reliability/docker-compose.faults.yml "$@"

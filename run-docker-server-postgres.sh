#!/usr/bin/env bash
set -euo pipefail
docker compose -f compose.yaml -f compose.postgres.example.yaml up -d --build

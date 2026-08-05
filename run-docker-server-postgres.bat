@echo off
setlocal
docker compose -f compose.yaml -f compose.postgres.example.yaml up -d --build

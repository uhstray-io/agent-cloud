#!/bin/bash
# runner-entrypoint.sh — Install hvac, the hashi_vault collection and sshpass on Semaphore runner boot.
# Mount this script into the runner container and set as entrypoint.
# Adds ~10-30s to container startup but survives image updates.
set -eo pipefail

echo "[runner-entrypoint] Installing hvac..."
pip install --quiet --no-cache-dir 'hvac>=2.0.0' 2>/dev/null

echo "[runner-entrypoint] Installing community.hashi_vault collection..."
ansible-galaxy collection install community.hashi_vault --force-with-deps 2>/dev/null || true

echo "[runner-entrypoint] Installing sshpass..."
command -v sshpass >/dev/null 2>&1 || apk add --no-cache sshpass >/dev/null 2>&1 || echo "[runner-entrypoint] sshpass not installed (needs root); the node bootstrap preflight will refuse"

echo "[runner-entrypoint] Dependencies ready."
exec "$@"

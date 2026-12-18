#!/usr/bin/env bash
# Project-local wrapper for the workspace state gate.
# The local team docs call `agents/verify-state.sh` from the project root.
set -euo pipefail
exec /home/byte/Area_51/agents/verify-state.sh "$@"

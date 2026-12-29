#!/usr/bin/env bash
set -euo pipefail
ROOT="${RBNX_PACKAGE_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
if ! command -v rbnx >/dev/null 2>&1; then
  echo "[chassis_arbiter/build] rbnx is not available" >&2
  exit 1
fi
echo "[chassis_arbiter/build] generating Robonix MCP bindings"
rbnx codegen -p "$ROOT" --mcp --ros2
echo "[chassis_arbiter/build] done"

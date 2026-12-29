#!/usr/bin/env bash
set -euo pipefail
ROOT="${RBNX_PACKAGE_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
ROS_SETUP="/opt/ros/${ROS_DISTRO:-humble}/setup.bash"
PROTO_STUB="${ROOT}/rbnx-build/codegen/proto_gen/atlas_pb2.py"
MCP_STUB="${ROOT}/rbnx-build/codegen/robonix_mcp_types/chassis_arbiter_control_mcp.py"
for required in "${ROS_SETUP}" "${PROTO_STUB}" "${MCP_STUB}"; do
  if [[ ! -r "${required}" ]]; then
    echo "Missing built runtime artifact: ${required}" >&2
    echo "Run this package's build command before start." >&2
    exit 1
  fi
done
ROBONIX_API_ROOT="$(rbnx path robonix-api)"
set +u
source "${ROS_SETUP}"
set -u
export PYTHONPATH="${ROBONIX_API_ROOT}:${ROOT}:${ROOT}/rbnx-build/codegen/proto_gen:${ROOT}/rbnx-build/codegen/robonix_mcp_types:${PYTHONPATH:-}"
exec python3 -m chassis_arbiter.provider

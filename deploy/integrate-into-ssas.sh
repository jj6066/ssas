#!/usr/bin/env bash
set -euo pipefail

echo "SSAS is already consolidated; using the canonical backend command." >&2
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/ssas-backend.sh" "$@"

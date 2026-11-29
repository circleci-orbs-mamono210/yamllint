#!/bin/bash
# Standalone entry point for callers running the source checkout.
set -euo pipefail

exec bash "$(dirname -- "${BASH_SOURCE[0]}")/execute.sh" --show-version

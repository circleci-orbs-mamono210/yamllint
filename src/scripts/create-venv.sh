#!/bin/bash
# Standalone entry for the same creation and prefix checks used by install.
set -euo pipefail
case "${BASH_SOURCE[0]}" in
    */*) script_dir="${BASH_SOURCE[0]%/*}" ;;
    *) script_dir=. ;;
esac
exec "$BASH" "$script_dir/install.sh" --create-venv-only

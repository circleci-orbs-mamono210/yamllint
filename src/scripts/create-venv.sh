#!/bin/bash
# Internal R2 creation step. Inputs use the caller's working directory and PATH.
set -euo pipefail

refuse_before_creation() {
    printf 'yamllint Orb: install: %s; no venv created; yamllint was not run\n' "$1" >&2
    exit 2
}

venv_path="${PARAM_VENV_PATH:-}"
python_path="${PARAM_PYTHON_PATH:-}"
if [[ -z "$venv_path" || "$venv_path" == *$'\n'* || "$venv_path" == *$'\r'* ]]; then
    refuse_before_creation "venv_path must be a nonempty path without LF or CR"
fi
if [[ "$venv_path" != /* ]]; then
    venv_path="$PWD/$venv_path"
fi
# lstat-style checks must also see a dangling link named with a trailing slash.
while [[ "$venv_path" != / && "$venv_path" == */ ]]; do
    venv_path="${venv_path%/}"
done
if [[ -e "$venv_path" || -L "$venv_path" ]]; then
    refuse_before_creation "venv_path already exists: $venv_path"
fi
parent="${venv_path%/*}"
# Resolve only the parent. Passing a symlink/.. path directly to Python's
# venv would let its lexical abspath() select a different directory.
if ! parent=$(cd -P -- "${parent:-/}" 2>/dev/null && printf '%s/' "${PWD%/}"); then
    refuse_before_creation "venv_path needs an existing, accessible parent: $venv_path"
fi
destination="$parent${venv_path##*/}"

if [[ -n "$python_path" ]]; then
    if [[ "$python_path" != /* || "$python_path" == *$'\n'* || "$python_path" == *$'\r'* ]]; then
        refuse_before_creation "python_path must be an absolute path without LF or CR"
    fi
    if [[ ! -f "$python_path" || ! -x "$python_path" ]]; then
        refuse_before_creation "python_path does not name an executable file"
    fi
    # Start the specified path before comparing file identities. Resolving a
    # venv's bin/python first would turn it into an apparent base interpreter.
    if ! inspected=$("$python_path" -I -c '
import os
import sys

if not sys.executable or not os.path.samefile(sys.argv[1], sys.executable):
    print("different executable")
elif sys.prefix != sys.base_prefix:
    print("venv")
else:
    # venv uses the directory of the invoked executable for its home. Use its real
    # path only after the original invocation has proved it is a base Python.
    # The trailing slash keeps shell command substitution from trimming its name.
    print(os.path.realpath(sys.executable), end="/")
' "$python_path"); then
        refuse_before_creation "could not inspect python_path"
    fi
    case "$inspected" in
        /*/) creator="${inspected%/}" ;;
        venv) refuse_before_creation "python_path selects a venv; a base Python is required" ;;
        *) refuse_before_creation "could not match python_path to the running Python executable" ;;
    esac
    if [[ ! "$python_path" -ef "$creator" ]]; then
        refuse_before_creation "could not match python_path to the running Python executable"
    fi
else
    if ! creator=$(type -P python3) || [[ ! -f "$creator" || ! -x "$creator" ]]; then
        refuse_before_creation "could not find an executable python3 on PATH"
    fi
fi

for variable in PIP_TARGET PIP_PREFIX PIP_ROOT PIP_PYTHON; do
    if [[ -n "${!variable+x}" ]]; then
        refuse_before_creation "$variable is set and can change the installation target"
    fi
done
case "${PIP_USER:-}" in
    1|[yY]|[yY][eE][sS]|[tT]|[tT][rR][uU][eE]|[oO][nN])
        refuse_before_creation "PIP_USER requests a user installation" ;;
esac

# venv itself reuses existing directories. Reserve the name atomically so a
# second caller cannot modify an entry created after the preflight checks.
mkdir "$destination" || {
    status=$?
    if [[ -e "$destination" || -L "$destination" ]]; then
        refuse_before_creation "venv_path already exists: $destination"
    fi
    printf 'yamllint Orb: install: mkdir exited %s at %s; no venv created; yamllint was not run\n' \
        "$status" "$destination" >&2
    exit "$status"
}
printf 'yamllint Orb: install: creating venv at %s with %s\n' "$destination" "$creator"
"$creator" -I -m venv "$destination" || {
    status=$?
    printf 'yamllint Orb: install: venv creation exited %s; inspect remaining files at %s; yamllint was not run\n' \
        "$status" "$destination" >&2
    exit "$status"
}

reason="could not verify bin/python"
if prefix=$("$destination/bin/python" -I -c '
import os
import sys

if not os.path.samefile(sys.prefix, sys.argv[1]):
    print("different prefix")
elif sys.prefix == sys.base_prefix:
    print("base prefix")
else:
    print("venv")
' "$destination"); then
    case "$prefix" in
        venv) reason="" ;;
        "different prefix") reason="sys.prefix does not match venv_path" ;;
        "base prefix") reason="sys.prefix equals sys.base_prefix" ;;
    esac
fi
if [[ -n "$reason" ]]; then
    printf 'yamllint Orb: install: venv prefix check failed (%s); inspect remaining files at %s; yamllint was not run\n' \
        "$reason" "$destination" >&2
    exit 2
fi

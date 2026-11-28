#!/bin/bash

set -euo pipefail

refuse() {
    printf 'yamllint Orb: install: %s; %s; yamllint was not run\n' "$1" "$refusal_detail" >&2
    exit 2
}

# Both explicit routes start the supplied path before resolving links. A venv
# interpreter may be a symlink to the base executable but reports a different prefix.
inspect_explicit_python() {
    local selected=$1 route=$2 inspected
    if [[ "$selected" != /* || "$selected" == *$'\n'* || "$selected" == *$'\r'* ]]; then
        refuse "python_path must be an absolute path without LF or CR"
    fi
    if [[ ! -f "$selected" || ! -x "$selected" ]]; then
        refuse "python_path does not name an executable file"
    fi
    if ! inspected=$("$selected" -I -c '
import os
import stat
import sys
import sysconfig

def managed():
    marker = os.path.join(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED")
    try:
        return stat.S_ISREG(os.stat(marker).st_mode)
    except FileNotFoundError:
        return False

if not sys.executable or not os.path.samefile(sys.argv[1], sys.executable):
    print("different executable")
elif sys.prefix != sys.base_prefix:
    print("venv")
elif sys.argv[2] == "R1" and managed():
    print("managed")
else:
    # Preserve trailing newlines in the resolved name across Bash substitution.
    print(os.path.realpath(sys.executable), end="/")
' "$selected" "$route"); then
        refuse "could not inspect the Python selected by python_path"
    fi
    case "$inspected" in
        /*/) ;;
        venv) refuse "python_path selects a venv; a base Python is required" ;;
        managed) refuse "selected base Python is externally managed (EXTERNALLY-MANAGED)" ;;
        *) refuse "could not match python_path to the running Python executable" ;;
    esac
    if [[ ! "$selected" -ef "${inspected%/}" ]]; then
        refuse "could not match python_path to the running Python executable"
    fi
    printf '%s' "$inspected"
}

check_pip_environment() {
    local variable
    for variable in PIP_TARGET PIP_PREFIX PIP_ROOT PIP_PYTHON; do
        if [[ -n "${!variable+x}" ]]; then
            refuse "$variable is set and can change the installation target"
        fi
    done
    case "${PIP_USER:-}" in
        1|[yY]|[yY][eE][sS]|[tT]|[tT][rR][uU][eE]|[oO][nN])
            refuse "PIP_USER requests a user installation" ;;
    esac
}

# Also used by the standalone creation entry point. Set destination to the
# exact directory validated by the child interpreter for the following pip call.
create_venv() {
    local venv_path="${PARAM_VENV_PATH:-}" python_path="${PARAM_PYTHON_PATH:-}"
    local parent creator prefix reason status
    local refusal_detail="no venv created"
    if [[ -z "$venv_path" || "$venv_path" == *$'\n'* || "$venv_path" == *$'\r'* ]]; then
        refuse "venv_path must be a nonempty path without LF or CR"
    fi
    if [[ "$venv_path" != /* ]]; then
        venv_path="$PWD/$venv_path"
    fi
    # lstat-style checks must also see a dangling link named with a trailing slash.
    while [[ "$venv_path" != / && "$venv_path" == */ ]]; do
        venv_path="${venv_path%/}"
    done
    if [[ -e "$venv_path" || -L "$venv_path" ]]; then
        refuse "venv_path already exists: $venv_path"
    fi
    parent="${venv_path%/*}"
    # Resolve only the parent. Passing a symlink/.. path directly to Python's
    # venv would let its lexical abspath() select a different directory.
    if ! parent=$(cd -P -- "${parent:-/}" 2>/dev/null && printf '%s/' "${PWD%/}"); then
        refuse "venv_path needs an existing, accessible parent: $venv_path"
    fi
    destination="$parent${venv_path##*/}"
    if [[ -n "$python_path" ]]; then
        # Standard venv locates its home relative to the executable invoked here.
        creator=$(inspect_explicit_python "$python_path" R2)
        creator="${creator%/}"
    else
        if ! creator=$(type -P python3) || [[ ! -f "$creator" || ! -x "$creator" ]]; then
            refuse "could not find an executable python3 on PATH"
        fi
    fi
    check_pip_environment

    # venv itself reuses existing directories. Reserve the name atomically so a
    # second caller cannot modify an entry created after the preflight checks.
    mkdir "$destination" || {
        status=$?
        if [[ -e "$destination" || -L "$destination" ]]; then
            refuse "venv_path already exists: $destination"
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
}

destination=""
if [[ "${1:-}" == --create-venv-only ]]; then
    create_venv
    exit 0
fi

requirement=yamllint
if [[ -n "$PARAM_VERSION" ]]; then
    requirement="yamllint==$PARAM_VERSION"
fi

python_path="${PARAM_PYTHON_PATH:-}"
if [[ -n "${PARAM_VENV_PATH:-}" ]]; then
    create_venv
    python_path="$destination/bin/python"
elif [[ -n "$python_path" ]]; then
    refusal_detail="nothing installed"
    inspect_explicit_python "$python_path" R1 >/dev/null
    check_pip_environment
    printf 'yamllint Orb: install: using base Python %s\n' "$python_path"
else
    exec python -m pip install "$requirement"
fi

# R0 above and the selected interpreter below are the two yamllint pip
# launch sites. Standard venv may bootstrap pip separately via ensurepip.
"$python_path" -I -m pip install "$requirement" || {
    status=$?
    printf 'yamllint Orb: install: pip exited %s; installation did not complete in %s\n' "$status" "${destination:-$python_path}" >&2
    exit "$status"
}

# A system copy (including a symlink out of the venv) cannot satisfy R2.
if [[ -n "$destination" ]]; then
    if ! origin=$("$python_path" -I -c '
from pathlib import Path
import sys
import yamllint

expected = Path(sys.argv[1]).resolve(strict=True)
module = Path(yamllint.__file__).resolve(strict=True)
if (Path(sys.prefix).samefile(expected) and sys.prefix != sys.base_prefix
        and module.is_file() and expected in module.parents):
    print("inside")
' "$destination") || [[ "$origin" != inside ]]; then
        printf 'yamllint Orb: install: could not verify yamllint inside %s; installed files may remain; yamllint was not run\n' \
            "$destination" >&2
        exit 2
    fi
fi

if ! reported=$("$python_path" -I -m yamllint --version); then
    printf 'yamllint Orb: install: post-install CLI check failed in %s; installed files may remain\n' "$python_path" >&2
    exit 2
fi
printf '%s\n' "$reported"
if [[ -n "$PARAM_VERSION" ]]; then
    # Compare the CLI's version using pip's own == semantics, including prefix
    # matches and equivalent release spellings. Some distro pips unbundle packaging.
    if ! "$python_path" -I -c '
import sys
try:
    from pip._vendor.packaging.specifiers import Specifier
except ImportError:
    from packaging.specifiers import Specifier

words = sys.argv[2].split()
matches = (len(words) == 2 and words[0] == "yamllint"
           and Specifier("==" + sys.argv[1]).contains(words[1], prereleases=True))
sys.exit(0 if matches else 1)
' "$PARAM_VERSION" "$reported"; then
        printf 'yamllint Orb: install: CLI version does not satisfy %s in %s; installed files may remain\n' \
            "$requirement" "$python_path" >&2
        exit 2
    fi
fi

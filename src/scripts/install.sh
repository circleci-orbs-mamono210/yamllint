#!/bin/bash

set -euo pipefail

requirement=yamllint
if [[ -n "$PARAM_VERSION" ]]; then
    requirement="yamllint==$PARAM_VERSION"
fi

python_path="${PARAM_PYTHON_PATH:-}"
if [[ -z "$python_path" ]]; then
    exec python -m pip install "$requirement"
fi

refuse() {
    printf 'yamllint Orb: install: %s; nothing installed; yamllint was not run\n' "$1" >&2
    exit 2
}

if [[ "$python_path" != /* || "$python_path" == *$'\n'* || "$python_path" == *$'\r'* ]]; then
    refuse "python_path must be an absolute path without LF or CR"
fi
if [[ ! -f "$python_path" || ! -x "$python_path" ]]; then
    refuse "python_path does not name an executable file"
fi

# Start the supplied path as written: resolving a venv's bin/python before
# starting it can make the same symlink appear to belong to the base Python.
if ! base=$("$python_path" -I -c '
import os
import stat
import sys
import sysconfig

if not sys.executable or not os.path.samefile(sys.argv[1], sys.executable):
    print("different executable")
elif sys.prefix != sys.base_prefix:
    print("venv")
else:
    marker = os.path.join(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED")
    try:
        managed = stat.S_ISREG(os.stat(marker).st_mode)
    except FileNotFoundError:
        managed = False
    print("managed" if managed else "base")
' "$python_path"); then
    refuse "could not inspect the Python selected by python_path"
fi
case "$base" in
    base) ;;
    venv) refuse "python_path selects a venv; a base Python is required" ;;
    managed) refuse "selected base Python is externally managed (EXTERNALLY-MANAGED)" ;;
    *) refuse "could not match python_path to the running Python executable" ;;
esac

for variable in PIP_TARGET PIP_PREFIX PIP_ROOT PIP_PYTHON; do
    if [[ -n "${!variable+x}" ]]; then
        refuse "$variable is set and can change the installation target"
    fi
done
case "${PIP_USER:-}" in
    1|[yY]|[yY][eE][sS]|[tT]|[tT][rR][uU][eE]|[oO][nN])
        refuse "PIP_USER requests a user installation" ;;
esac

# For #5565: the R0 exec above and the R1 command below are the only pip launches.
# R1 calls pip even if already installed. There is no pip version probe.
printf 'yamllint Orb: install: using base Python %s\n' "$python_path"
"$python_path" -I -m pip install "$requirement" || {
    status=$?
    printf 'yamllint Orb: install: pip exited %s; installation did not complete in %s\n' "$status" "$python_path" >&2
    exit "$status"
}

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

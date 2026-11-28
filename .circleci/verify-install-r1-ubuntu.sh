#!/bin/bash
# Manual L1 against the two actual stage-A Ubuntu images. Run from a checkout with Docker.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
install_script=$root/src/scripts/install.sh
printf 'checkout=%s\n' "$(git -C "$root" rev-parse HEAD)"
git -C "$root" status --short -- src/scripts/install.sh
for release in 22.04 24.04; do
    printf '\nTesting ubuntu:%s (stage A)\n' "$release"
    docker run --rm -i --platform linux/amd64 \
        -v "$install_script:/orb-install.sh:ro" "ubuntu:$release" bash -se -- "$release" <<'STAGE_A'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends python3 python3-pip git ca-certificates openssh-client
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == "$1" && "$(id -u)" == 0 ]]
printf 'os=%s uid=%s arch=%s\n' "$PRETTY_NAME" "$(id -u)" "$(uname -m)"
sha256sum /orb-install.sh
if command -v python >/dev/null 2>&1; then
    echo 'Stage A requires python3 without a python command.' >&2
    exit 1
fi
base=$(command -v python3)
"$base" -I -c 'import importlib.util,sys; print(sys.version, sys.executable, sys.prefix, sys.base_prefix); assert sys.prefix == sys.base_prefix and importlib.util.find_spec("yamllint") is None'
marker=$("$base" -I -c 'import os,sysconfig; print(os.path.join(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED"))')
export PARAM_PYTHON_PATH="$base" PARAM_VERSION=1.38.0
if [[ "$1" == 24.04 ]]; then
    [[ -f "$marker" ]]
    before=$(sha256sum "$marker")
    result=0
    bash -x /orb-install.sh > /tmp/install.out 2> /tmp/install.err || result=$?
    cat /tmp/install.err
    [[ "$result" == 2 ]]
    grep -E '^yamllint Orb: install: .*externally managed.*yamllint was not run$' /tmp/install.err
    if grep -Eq '^\++ [^ ]+ -I -m pip( |$)' /tmp/install.err; then
        echo 'The install script reached a pip invocation.' >&2
        exit 1
    fi
    [[ "$(sha256sum "$marker")" == "$before" ]]
    "$base" -I -c 'import importlib.util; assert importlib.util.find_spec("yamllint") is None'
    printf 'E04: install=%s, marker and base installation preserved\n' "$result"
else
    [[ ! -e "$marker" ]]
    # Keep the wheel inputs for the subsequent unprivileged no-write/write controls.
    mkdir /tmp/r1-wheels
    "$base" -I -m pip download -d /tmp/r1-wheels "yamllint==$PARAM_VERSION"
    export PIP_FIND_LINKS=/tmp/r1-wheels PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
    bash /orb-install.sh
    [[ "$("$base" -I -m yamllint --version)" == "yamllint $PARAM_VERSION" ]]
    "$base" -I -c 'import sys,yamllint; print(sys.executable, yamllint.__file__)'
    # The same installed version can succeed without writes. Reinstallation needs a write.
    runuser -u nobody -- bash /orb-install.sh
    result=0
    runuser -u nobody -- env PIP_FORCE_REINSTALL=1 bash /orb-install.sh > /tmp/reinstall.log 2>&1 || result=$?
    cat /tmp/reinstall.log
    [[ "$result" != 0 ]]
    grep -F "yamllint Orb: install: pip exited $result;" /tmp/reinstall.log
    grep -i 'permission denied' /tmp/reinstall.log
    printf 'E03: root install=0, existing version without writes=0, forced write=%s\n' "$result"
fi
STAGE_A
done

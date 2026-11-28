#!/bin/bash
# E04 L1. Keep the image identity, tested checkout, and per-input evidence on the host.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
evidence_dir=${1:-$(mktemp -d "${TMPDIR:-/tmp}/yamllint-5563-e04.XXXXXX")}
mkdir -p "$evidence_dir"
log=$(mktemp "$evidence_dir/e04.XXXXXX")
printf 'E04 evidence: %s\n' "$log"
{
    printf 'checkout=%s\n' "$(git -C "$root" rev-parse HEAD)"
    for file in src/scripts/install.sh src/commands/install.yml .circleci/test-install-venv.py \
                .circleci/test-create-venv.py .circleci/verify-install-r2-ubuntu.sh; do
        printf 'working_blob=%s  %s\n' "$(git -C "$root" hash-object "$file")" "$file"
        git -C "$root" status --short -- "$file"
    done
    docker pull --platform linux/amd64 ubuntu:24.04
    image=$(docker image inspect --format '{{.Id}}' ubuntu:24.04)
    docker image inspect --format 'image={{.Id}} digests={{json .RepoDigests}}' "$image"
    docker run --rm -i --platform linux/amd64 \
        -v "$root/src/scripts/install.sh:/orb/src/scripts/install.sh:ro" \
        -v "$root/.circleci/test-install-venv.py:/orb/.circleci/test-install-venv.py:ro" \
        -v "$root/.circleci/test-create-venv.py:/orb/.circleci/test-create-venv.py:ro" \
        "$image" bash -se <<'E04'
set -euo pipefail
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 && "$(id -u)" == 0 && "$(dpkg --print-architecture)" == amd64 ]]
printf 'os=%s uid=%s arch=%s\n' "$PRETTY_NAME" "$(id -u)" "$(uname -m)"
sha256sum /orb/src/scripts/install.sh
export DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1
apt-get update -qq
apt-get install -y --no-install-recommends python3 python3-pip git ca-certificates openssh-client
if command -v python >/dev/null 2>&1; then
    echo 'E04 requires python3 without a python command on PATH.' >&2
    exit 1
fi
python3 -I -c 'import pathlib,sysconfig; assert (pathlib.Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED").is_file()'
apt-get install -y --no-install-recommends python3-venv
dpkg-query -W python3 python3-pip python3-venv git ca-certificates openssh-client
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
wheels=$(mktemp -d)
python3 -I -m pip download --dest "$wheels" 'yamllint==1.38.0'
export PIP_NO_INDEX=1 PIP_FIND_LINKS="$wheels"

python3 -I - /orb/src/scripts/install.sh <<'REAL_INSTALL'
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

script = Path(sys.argv[1])
base = Path(shutil.which("python3"))
probe = """
import hashlib, importlib.metadata as md, importlib.util, json
from pathlib import Path
import sys, sysconfig
spec = importlib.util.find_spec("yamllint")
marker = Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED"
packages = sorted((d.metadata["Name"], d.version) for d in md.distributions())
print(json.dumps(dict(executable=sys.executable, prefix=sys.prefix, base_prefix=sys.base_prefix,
    marker=str(marker), marker_sha256=hashlib.sha256(marker.read_bytes()).hexdigest() if marker.is_file() else None,
    packages_sha256=hashlib.sha256(json.dumps(packages).encode()).hexdigest(),
    yamllint=str(Path(spec.origin).resolve()) if spec else None)))
"""

def snapshot(python):
    return json.loads(subprocess.check_output([python, "-I", "-c", probe], text=True))

with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    before = snapshot(base)
    print(json.dumps({"base_before": before}), flush=True)
    assert before["marker_sha256"] and before["yamllint"] is None and before["prefix"] == before["base_prefix"]
    for name, selected in (("auto", ""), ("explicit", str(base))):
        target = work / (name + " venv")
        assert not target.exists()
        print(json.dumps({"case": name, "venv_before": None, "venv_path": str(target), "python_path": selected}), flush=True)
        env = dict(os.environ, PARAM_VERSION="1.38.0", PARAM_PYTHON_PATH=selected, PARAM_VENV_PATH=target.name)
        result = subprocess.run(["bash", script], cwd=work, env=env)
        print(json.dumps({"case": name, "install_exit": result.returncode}), flush=True)
        assert result.returncode == 0
        python = target / "bin/python"
        after = snapshot(python)
        cli = subprocess.run([python, "-I", "-m", "yamllint", "--version"], text=True, capture_output=True)
        base_after = snapshot(base)
        print(json.dumps({"case": name, "venv_after": after, "base_after": base_after,
                          "cli": cli.stdout.strip(), "cli_exit": cli.returncode}), flush=True)
        assert target.samefile(after["prefix"]) and after["prefix"] != after["base_prefix"]
        assert Path(before["prefix"]).samefile(after["base_prefix"])
        assert after["yamllint"] and Path(after["yamllint"]).is_relative_to(target)
        assert cli.returncode == 0 and cli.stdout.strip() == "yamllint 1.38.0" and base_after == before
REAL_INSTALL
# Run the public-entry fault controls on the same image, including both
# post-creation prefix failures and the tap on the yamllint pip invocation.
python3 /orb/.circleci/test-install-venv.py -v
E04
} 2>&1 | tee "$log"

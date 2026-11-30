#!/usr/bin/env python3
"""Run the assigned L1/L4 suites and retain their logs and observer identities."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
EVIDENCE = Path("/tmp/yamllint-route/evidence")


def completed(log, exit_code, expected):
    totals = re.findall(r"^Ran (\d+) tests? in [^\n]+$", log, re.M)
    actual = int(totals[0]) if len(totals) == 1 else None
    passed = exit_code == 0 and actual == expected and log.rstrip().endswith("\nOK")
    return actual, passed


def main():
    job = os.environ["ROUTE_JOB"]
    manifest = json.loads((HERE / "compatibility-contract.json").read_text())
    assigned = manifest["route_suites"][job]
    identity = json.loads((EVIDENCE / "identity.json").read_text())
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
    if (not assigned or identity["commit"] != commit or identity["job"] != job
            or identity["configured_image"] != os.environ["ROUTE_IMAGE"]
            or os.environ.get("CIRCLE_SHA1") != commit or os.environ.get("CIRCLECI") != "true"):
        raise SystemExit("Suite assignment, candidate or environment differs from the runtime record")
    subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=HERE, check=True)
    observer_dir = EVIDENCE / "observer-files"
    observer_dir.mkdir(exist_ok=True)
    observers = {}
    for name in ("route-observer.py", "k4-pip-observer.py"):
        source = (HERE / name).read_bytes()
        observers[name] = hashlib.sha256(source).hexdigest()
        if observers[name] != manifest["feature_suite_sha256"][name]:
            raise SystemExit(f"Observer hash mismatch: {name}")
        (observer_dir / name).write_bytes(source)
    record = dict(identity=identity, runner=sys.executable, python=sys.version, assigned=assigned,
                  observer_sha256=observers, results={})
    output = EVIDENCE / "l1-results.json"
    output.write_text(json.dumps(record, indent=2) + "\n")
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("PARAM_") and key not in {"BASH_ENV", "ENV", "CDPATH", "YAMLLINT_CONFIG_FILE"}}
    env["ROUTE_SUITE_EVIDENCE"] = str(EVIDENCE)
    for name, expected in assigned.items():
        suite = HERE / name
        sha = hashlib.sha256(suite.read_bytes()).hexdigest()
        if sha != manifest["feature_suite_sha256"][name]:
            raise SystemExit(f"Suite hash mismatch: {name}")
        result = subprocess.run([sys.executable, str(suite), "-v"], cwd=HERE.parent,
                                env=env, capture_output=True, text=True)
        (EVIDENCE / (name + ".log")).write_text(result.stdout + result.stderr)
        actual, passed = completed(result.stderr, result.returncode, expected)
        record["results"][name] = dict(expected=expected, actual=actual, exit=result.returncode,
                                       sha256=sha, passed=passed)
        output.write_text(json.dumps(record, indent=2) + "\n")
        print(f"{name}: {actual}/{expected}, exit {result.returncode}", flush=True)
        if not passed:
            print(result.stderr, file=sys.stderr)
            raise SystemExit(f"Failed or incomplete suite: {name}")
    if record["results"].keys() != assigned.keys():
        raise SystemExit("An assigned suite did not run")
    record["passed"] = True
    output.write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Observe real install/execute steps on a fresh source CI worker."""
from collections import Counter
import hashlib
import importlib.metadata as metadata
import importlib.util
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import sysconfig

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = Path("/tmp/yamllint-route")
OUT = WORK / "evidence"
A, B = WORK / "A", WORK / "B"
PRIMARY = "1.38.0"
OTHER = "1.37.1"
JOB = os.environ["ROUTE_JOB"]
IMAGE = os.environ["ROUTE_IMAGE"]
R1 = JOB == "route-e03-r1"
R2 = JOB.endswith("-r2")
UBUNTU = IMAGE.startswith("ubuntu:")
CONFIG = "extends: default\nyaml-files: ['*.yml', '*.yaml']\nignore: ['!keep.yml', 'fixtures/']\n"
TARGET = "fixtures/keep.yml"
LISTED = sorted([TARGET, "fixtures/sub/keep.yml"])


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def save(name, data):
    (OUT / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def read(name):
    return json.loads((OUT / name).read_text())


def output(*argv):
    return subprocess.check_output(argv, text=True).strip()


def call(*argv):
    subprocess.run(argv, check=True)


def package(name):
    result = subprocess.run(["dpkg-query", "-W", "-f=${Status} ${Version}", name], text=True, capture_output=True)
    return result.stdout.split()[-1] if result.stdout.startswith("install ok installed ") else None


def base_state():
    marker = Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED"
    spec = importlib.util.find_spec("yamllint")
    packages = sorted((dist.metadata["Name"] or "", dist.version) for dist in metadata.distributions())
    return dict(executable=sys.executable, prefix=sys.prefix, base_prefix=sys.base_prefix,
                yamllint=spec.origin if spec else None, marker=str(marker),
                marker_sha256=hashlib.sha256(marker.read_bytes()).hexdigest() if marker.is_file() else None,
                packages_sha256=hashlib.sha256(json.dumps(packages).encode()).hexdigest())


def subprocess_case(name, script, env, *args):
    result = subprocess.run(["bash", ROOT / "src/scripts" / script, *args], env={**os.environ, **env},
                            capture_output=True, text=True)
    save(name + ".json", dict(input=env, exit=result.returncode, stdout=result.stdout, stderr=result.stderr))
    return result


def stage_a():
    OUT.mkdir(parents=True, exist_ok=False)
    commit = output("git", "rev-parse", "HEAD")
    require(os.environ.get("CIRCLECI") == "true" and os.environ.get("CIRCLE_SHA1") == commit,
            "Candidate SHA does not match the CircleCI checkout")
    call("git", "diff", "--quiet", "HEAD")
    os_release = dict(line.split("=", 1) for line in Path("/etc/os-release").read_text().splitlines() if "=" in line)
    state = base_state()
    record = dict(job=JOB, configured_image=IMAGE, commit=commit, ci={
        k: os.environ.get(k) for k in ("CIRCLE_JOB", "CIRCLE_BUILD_URL", "CIRCLE_BUILD_NUM", "CIRCLE_WORKFLOW_ID")},
        architecture=platform.machine(), os=os_release["PRETTY_NAME"].strip('"'), uid=os.getuid(),
        python=platform.python_version(), pip=output(sys.executable, "-I", "-m", "pip", "--version"),
        path_python=shutil.which("python"), path_python3=shutil.which("python3"), base=state)
    save("identity.json", record)
    require(state["prefix"] == state["base_prefix"], "Expected the image's base interpreter")
    if not UBUNTU:
        minor = ".".join(map(str, sys.version_info[:2]))
        require(IMAGE == "cimg/python:" + minor and not state["marker_sha256"]
                and record["uid"] != 0 and record["path_python"], "Unexpected cimg base")
        return
    require(os_release["ID"].strip('"') == "ubuntu" and os_release["VERSION_ID"].strip('"') == IMAGE.split(":")[1]
            and os.getuid() == 0 and not shutil.which("python") and os.path.samefile(sys.executable, "/usr/bin/python3"),
            "Ubuntu stage A identity mismatch")
    packages = {p: package(p) for p in ("python3", "python3-pip", "git", "ca-certificates", "openssh-client", "python3-venv")}
    save("stage-a.json", dict(packages=packages, base=state))
    require(all(packages[p] for p in packages if p != "python3-venv") and not packages["python3-venv"],
            "Unexpected stage A package set")
    managed = IMAGE == "ubuntu:24.04"
    require(bool(state["marker_sha256"]) == managed and not state["yamllint"], "Unexpected Ubuntu base or marker")
    if managed:
        result = subprocess_case("managed-r1", "install.sh", dict(PARAM_PYTHON_PATH="/usr/bin/python3",
                                 PARAM_VENV_PATH="", PARAM_VERSION=PRIMARY))
        after = base_state()
        save("managed-r1-base.json", dict(before=state, after=after))
        require((result.returncode, result.stdout, result.stderr) == (2, "",
                "yamllint Orb: install: selected base Python is externally managed (EXTERNALLY-MANAGED); "
                "nothing installed; yamllint was not run\n") and after == state, "Managed R1 refusal or preservation failed")
    if R2:
        target = WORK / "before-stage-b"
        result = subprocess_case("stage-a-r2", "install.sh", dict(PARAM_VENV_PATH=str(target),
                                 PARAM_PYTHON_PATH="/usr/bin/python3", PARAM_VERSION=PRIMARY))
        require(result.returncode != 0 and "venv creation exited" in result.stderr
                and (target / "pyvenv.cfg").is_file() and (target / "bin/python").is_file(),
                "Stage A did not exercise incomplete venv creation")
        refused = subprocess_case("stage-a-incomplete-execute", "execute.sh",
                                  dict(PARAM_VENV_PATH=str(target), PARAM_PYTHON_PATH=""), "--show-version")
        require(refused.returncode == 2 and "could not import yamllint" in refused.stderr, "Incomplete venv accepted")


def fixture_venv(path, version):
    # Even on stage A, stdlib venv --without-pip needs no ensurepip package.
    call(sys.executable, "-I", "-m", "venv", "--without-pip", path)
    python = path / "bin/python"
    site = output(python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))")
    call(sys.executable, "-I", "-m", "pip", "install", "--disable-pip-version-check", "--target", site, "yamllint==" + version)
    require(output(python, "-I", "-m", "yamllint", "--version") == "yamllint " + version, "Fixture version mismatch")


def prepare():
    if UBUNTU and R2:
        version = package("python3-venv")
        save("stage-b.json", dict(python3_venv=version, base=base_state()))
        require(version and not read("stage-a.json")["packages"]["python3-venv"], "Missing distinct stage B")
    if R2:
        save("base-before-install.json", base_state())
    require(not A.exists(), "Primary target already exists")
    fixture_venv(B, OTHER)
    if not (R1 or R2):
        fixture_venv(A, PRIMARY)
    tools = WORK / "path-bin"
    tools.mkdir()
    decoy = tools / "yamllint"
    decoy.write_text(f'#!/bin/sh\nexport ROUTE_PATH_CLI=1\nexec {B}/bin/python -I -m yamllint "$@"\n')
    decoy.chmod(0o755)
    (ROOT / "fixtures").mkdir()
    (ROOT / "fixtures/sub").mkdir()
    for name in (*LISTED, "fixtures/drop.yml"):
        (ROOT / name).write_text("---\nkey: value\n", encoding="utf-8")
    (WORK / "listing.yml").write_text(CONFIG)
    listing = output(decoy, "--config-file", WORK / "listing.yml", "--list-files", "--", "fixtures")
    require(listing == "", "PATH yamllint no longer distinguishes the listing fixture")
    # A fixed PATH value makes re-sourcing the user's BASH_ENV idempotent.
    path = str(tools) + os.pathsep + os.environ["PATH"]
    with Path(os.environ["BASH_ENV"]).open("a", encoding="utf-8") as stream:
        stream.write("\nexport ROUTE_USER_MARKER=present\nexport PATH=" + shlex.quote(path) + "\n")
    require(not (ROOT / "select.py").exists(), "Isolation fixture collides with checkout")
    (ROOT / "select.py").write_text(
        f"with open({str(OUT / 'cwd-select')!r}, 'a') as f: f.write('loaded\\n')\n"
        "raise RuntimeError('route cwd select control')\n")
    control = subprocess.run([sys.executable, "-c", "import select"], capture_output=True, text=True)
    shadow = OUT / "cwd-select"
    save("isolation-control.json", dict(exit=control.returncode, cwd_select=shadow.exists()))
    if UBUNTU:
        require(control.returncode == 0 and not shadow.exists(), "Unexpected distro select behavior")
    else:
        require(control.returncode != 0 and shadow.is_file() and "route cwd select control" in control.stderr,
                "Unisolated select control failed to load the cwd fixture")
        shadow.unlink()


def user_environment():
    bash_env = Path(os.environ["BASH_ENV"])
    return dict(path=os.environ["PATH"], bash_env=str(bash_env),
                bash_env_sha256=hashlib.sha256(bash_env.read_bytes()).hexdigest(),
                marker=os.environ.get("ROUTE_USER_MARKER"), yamllint=shutil.which("yamllint"),
                python3=shutil.which("python3"))


def baseline():
    state = user_environment()
    save("user-before.json", state)
    require(state["marker"] == "present" and state["yamllint"] == str(WORK / "path-bin/yamllint"),
            "User step did not receive its prepared PATH and BASH_ENV")


def check_user(label):
    state = user_environment()
    save("user-" + label + ".json", state)
    require(state == read("user-before.json"), "User PATH or BASH_ENV changed: " + label)


def hook(python):
    lookup = """import os, site, sys
print(next(p for p in site.getsitepackages() if p in sys.path and os.path.isdir(p) and os.access(p, os.W_OK)))"""
    site = Path(output(python, "-I", "-c", lookup))
    dest = site / "_orb_route_5573.pth"
    with dest.open("x", encoding="utf-8") as stream:
        stream.write(f"import runpy; runpy.run_path({str(HERE / 'route-observer.py')!r})['observe']({str(OUT)!r})\n")
    return str(dest)


def start():
    check_user("after-install" if R1 or R2 else "after-user-setup")
    selected = Path("/usr/bin/python3") if R1 else A / "bin/python"
    query = """import json,sys,yamllint
print(json.dumps(dict(executable=sys.executable, prefix=sys.prefix, base_prefix=sys.base_prefix,
                      origin=yamllint.__file__, version=yamllint.__version__)))"""
    target = json.loads(output(selected, "-I", "-c", query))
    save("primary.json", target)
    require(target["version"] == PRIMARY and Path(target["origin"]).is_relative_to(target["prefix"]),
            "Primary installation or import origin mismatch")
    if R1:
        require(target["prefix"] == target["base_prefix"] and not base_state()["marker_sha256"],
                "Expected an unmanaged base installation")
    else:
        require(Path(target["prefix"]) == A and target["base_prefix"] == sys.base_prefix, "Wrong selected venv")
    if R2:
        require(base_state() == read("base-before-install.json"), "R2 altered the base installation")
    base = Path(sys.executable)
    interpreters = [base, B / "bin/python"] + ([] if R1 else [selected])
    save("hooks.json", [hook(python) for python in interpreters])
    origins = output(base, "-I", "-c", "import json,os,select,stat,sys; "
                     "print(json.dumps({m.__name__:m.__spec__.origin for m in (os,select,stat,sys)}))")
    save("helper.json", dict(executable=output("python3", "-I", "-c", "import sys; print(sys.executable)"),
                             prefix=sys.prefix, origins=json.loads(origins)))
    (OUT / "window").write_text("primary")


def verify_window(label):
    check_user("after-" + label)
    require((OUT / "window").read_text() == label, "Unexpected step sequence")
    (OUT / "window").unlink()
    events = [json.loads(line) for line in (OUT / "launches.jsonl").read_text().splitlines()]
    events = [row for row in events if row["window"] == label]
    primary = label == "primary"
    via_path = label == "default"
    target = read("primary.json") if primary else dict(executable=str(B / "bin/python"), prefix=str(B), version=OTHER)
    version_step = ("display", ["--version"])
    preflight = ("body", ["--version"])
    lint = ("body", ["--", TARGET])
    listing = ("body", ["--config-file", str(WORK / "listing.yml"), "--list-files", "--", "fixtures"])
    expected = [version_step, lint] if via_path else [version_step, preflight, lint]
    if primary:
        expected.extend([version_step, preflight, listing])
    cli = [e for e in events if e["action"] == "yamllint"]
    require([(e["step"], e["args"]) for e in cli] == expected, f"Missing, extra or misrouted {label} CLI launch")
    for row in cli:
        require(row["executable"] == target["executable"] and row["prefix"] == target["prefix"]
                and row["version"] == target["version"] and Path(row["origin"]).resolve().is_relative_to(Path(target["prefix"]))
                and row["isolated"] == 1 and row["via_path"] == via_path, f"Wrong executable, module or PATH route in {label}")
    helpers = [e for e in events if e["action"] != "yamllint"]
    actions = ["prepare", "forward", "finalize"] if primary else []
    require(Counter(e["action"] for e in helpers) == Counter(actions), "Unexpected save helper calls")
    reference = read("helper.json")
    for event in helpers:
        require(event["executable"] == reference["executable"] and event["prefix"] == reference["prefix"]
                and event["isolated"] == 1 and event["origins"] == reference["origins"], "Wrong save helper or imports")
    require(not (OUT / "cwd-select").exists(), "A real Orb step imported the cwd shadow")
    if primary:
        require(sorted((OUT / "primary.list").read_text().splitlines()) == LISTED, "Wrong version-dependent listing")
    save(label + "-result.json", dict(commit=read("identity.json")["commit"], job=JOB, result="passed", launches=events))
    if primary and R2:
        (OUT / "window").write_text("alternate")
    elif label == "alternate" or (primary and not R1):
        (OUT / "window").write_text("default")


def finish():
    require(not (OUT / "window").exists(), "A runtime window is incomplete")
    labels = ["primary"] + (["alternate"] if R2 else []) + ([] if R1 else ["default"])
    for label in labels:
        require(read(label + "-result.json")["result"] == "passed", "Missing runtime result: " + label)
    for path in read("hooks.json"):
        Path(path).unlink()
    (ROOT / "select.py").unlink()
    if R2:
        target = WORK / "failed-install"
        values = dict(PARAM_VERSION="0.0.0", PARAM_VENV_PATH=str(target), PARAM_PYTHON_PATH="", PIP_NO_INDEX="1", PIP_FIND_LINKS="")
        result = subprocess_case("unavailable-version", "install.sh", values)
        require(result.returncode != 0 and f"pip exited {result.returncode}" in result.stderr,
                "A real pip installation failure was not propagated")
        follow = subprocess_case("execute-after-failure", "execute.sh", dict(PARAM_PYTHON_PATH="",
                                 PARAM_VENV_PATH=str(target)), "--show-version")
        require(follow.returncode == 2 and "could not import yamllint" in follow.stderr, "Used an old selection")
        require(base_state() == read("base-before-install.json"), "R2 changed the base")
    check_user("final")
    save("runtime-result.json", dict(identity=read("identity.json"), windows=labels, passed=True))


if __name__ == "__main__":
    actions = {"stage-a": stage_a, "prepare": prepare, "baseline": baseline, "start": start, "finish": finish}
    action, = sys.argv[1:]
    if action in ("primary", "alternate", "default"):
        verify_window(action)
    else:
        actions[action]()

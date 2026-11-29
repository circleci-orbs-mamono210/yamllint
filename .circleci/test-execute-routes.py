#!/usr/bin/env python3
"""L1. Run both public execute steps with independently identifiable Python environments."""
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile
import unittest

import yaml


HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "src"
INSTALL = SRC / "scripts/install.sh"
EXECUTE = (SRC / "scripts/execute.sh").read_text()
COMMAND = yaml.safe_load((SRC / "commands/execute.yml").read_text())
BASH = shutil.which("bash")
fixture = runpy.run_path(str(HERE / "test-install-venv.py"))
R1, R2, R3 = "1.37.1", "1.38.0", "1.36.2"
CLI = '''import json, os, sys
from importlib.metadata import version
from pathlib import Path
args = sys.argv[1:]
release = version("yamllint")
with open(os.environ["ROUTE_EVENTS"], "a") as log:
    print(json.dumps(dict(args=args, launcher=sys.orig_argv[:4], prefix=sys.prefix,
                          module=str(Path(__file__).resolve()), version=release)), file=log)
if args == ["--version"]:
    print("yamllint " + release)
elif "--list-files" in args:
    print(args[-1])
else:
    print("lint " + release)
'''


def invoke(argv, cwd, env):
    return subprocess.run(argv, cwd=cwd, env=env, text=True, capture_output=True, timeout=90)


def bindings(step, values):
    result = {}
    for key, expression in step["environment"].items():
        name = re.fullmatch(r"<< parameters\.(\w+) >>", expression)[1]
        value = values.get(name, COMMAND["parameters"][name]["default"])
        result[key] = str(value).lower() if isinstance(value, bool) else str(value)
    return result


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="orb execute routes ")
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        wheels = cls.root / "wheels"
        wheels.mkdir()
        for release in (R1, R2, R3):
            fixture["make_wheel"](wheels, version=release, cli=CLI)
        cls.base, _ = fixture["base_at"](cls.root / "base A")
        cls.job_env = {k: v for k, v in os.environ.items() if not k.startswith(("PIP_", "PARAM_"))
                   and k not in ("CDPATH", "BASH_ENV", "ENV", "VIRTUAL_ENV")}
        cls.job_env.update(PIP_FIND_LINKS=wheels.as_uri(), PIP_NO_INDEX="1", PIP_NO_CACHE_DIR="1",
                       PIP_DISABLE_PIP_VERSION_CHECK="1", ROUTE_EVENTS=str(cls.root / "setup.events"))
        cls.orb_venv = cls.root / "Orb venv"
        cls.user_venv = cls.root / "user B"
        # Bootstrap and install only into this test's private Python prefixes.
        setup = [
            ([cls.base, "-I", "-m", "ensurepip"], {}),
            ([BASH, INSTALL], dict(PARAM_PYTHON_PATH=str(cls.base), PARAM_VERSION=R1)),
            ([BASH, INSTALL], dict(PARAM_PYTHON_PATH=str(cls.base), PARAM_VENV_PATH=str(cls.orb_venv), PARAM_VERSION=R2)),
            ([cls.base, "-I", "-m", "venv", cls.user_venv], {}),
            ([cls.user_venv / "bin/python", "-I", "-m", "pip", "install", "yamllint==" + R3], {}),
        ]
        for argv, extra in setup:
            result = invoke(argv, cls.root, {**cls.job_env, **extra})
            if result.returncode:
                raise RuntimeError(result.stderr + result.stdout)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.events = self.work / "module.log"
        self.path_log = self.work / "path.log"
        tools = self.work / "tools"
        tools.mkdir()
        fixture["shell"](tools / "yamllint", r'''printf '%s\n' "$*" >> "$PATH_CALLS"
case "$1" in
    --version) echo 'yamllint 9.9.9' ;;
    *) echo 'PATH body' ;;
esac''')
        self.bash_env = self.work / "job-env"
        self.bash_env.write_text("export USER_STEP_MARKER=preserved\n")
        self.env = dict(self.job_env, ROUTE_EVENTS=str(self.events), PATH_CALLS=str(self.path_log),
                        BASH_ENV=str(self.bash_env), PATH=os.pathsep.join(map(str, (tools, self.base.parent, self.job_env["PATH"]))))
        (self.work / "input file.yml").write_text("---\nok: true\n")

    def install(self, release, **selection):
        env = dict(self.env, PARAM_VERSION=release, PARAM_PYTHON_PATH="", PARAM_VENV_PATH="")
        env.update({k: str(v) for k, v in selection.items()})
        result = invoke([BASH, INSTALL], self.work, env)
        print(json.dumps(dict(stage="install", selection=selection, version=release, exit=result.returncode,
                              diagnostic=[s for s in result.stderr.splitlines() if s.startswith("yamllint Orb:")]), default=str))
        return result

    def run_step(self, index, **values):
        step = COMMAND["steps"][index]["run"]
        command = step["command"].replace("<<include(scripts/execute.sh)>>", EXECUTE)
        self.events.write_text("")
        self.path_log.write_text("")
        result = invoke([BASH, "-c", command], self.work,
                        {**self.env, **bindings(step, dict(targets="input file.yml", **values))})
        events = [json.loads(line) for line in self.events.read_text().splitlines()]
        fallback = self.path_log.read_text().splitlines()
        print(json.dumps(dict(step=step["name"], selection=values, exit=result.returncode, calls=events,
                              path_calls=fallback, stdout=result.stdout, stderr=result.stderr), default=str))
        return result, events, fallback

    def selected(self, selection, python, prefix, release, listing=False):
        target = "input file.yml"
        for index in (0, 1):
            result, events, fallback = self.run_step(index, list_files=listing, **selection)
            expected = "yamllint " + release if index == 0 else target if listing else "lint " + release
            self.assertEqual((result.returncode, result.stdout, result.stderr, fallback), (0, expected + "\n", "", []))
            body = (["--list-files"] if listing else []) + ["--", target]
            self.assertEqual([e["args"] for e in events], [["--version"]] + ([body] if index else []))
            for event in events:
                self.assertEqual(event["launcher"], [str(python), "-I", "-m", "yamllint"])
                self.assertEqual((event["version"], Path(event["prefix"])), (release, prefix))
                self.assertIn(prefix, Path(event["module"]).parents)

    def legacy(self):
        for index, args, stdout in ((0, "--version", "yamllint 9.9.9"), (1, "-- input file.yml", "PATH body")):
            result, events, fallback = self.run_step(index)
            self.assertEqual((result.returncode, result.stdout, result.stderr, events, fallback),
                             (0, stdout + "\n", "", [], [args]))

    def test_all_selected_routes(self):
        for selection, python, prefix, release in (
            (dict(python_path=self.base), self.base, self.base.parent.parent, R1),
            (dict(venv_path=self.orb_venv), self.orb_venv / "bin/python", self.orb_venv, R2),
            (dict(venv_path=self.user_venv), self.user_venv / "bin/python", self.user_venv, R3),
        ):
            for listing in (False, True):
                with self.subTest(release=release, listing=listing):
                    self.selected(selection, python, prefix, release, listing)

    def test_legacy_with_and_without_install(self):
        self.legacy()  # R0e skips install
        result = self.install(R1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.legacy()  # R0

    def test_different_execute_selection_after_install(self):
        self.assertEqual(self.install(R1, PARAM_PYTHON_PATH=self.base).returncode, 0)
        self.selected(dict(venv_path=self.user_venv), self.user_venv / "bin/python", self.user_venv, R3)

    def test_same_job_switches_back_to_path(self):
        user_step = [BASH, "-c", 'printf "%s\\n" "$PATH" "$BASH_ENV" "$USER_STEP_MARKER"']
        before = self.bash_env.read_bytes()
        expected = [self.env["PATH"], str(self.bash_env), "preserved"]
        for check in (
            lambda: self.selected(dict(python_path=self.base), self.base, self.base.parent.parent, R1),
            lambda: self.selected(dict(venv_path=self.user_venv), self.user_venv / "bin/python", self.user_venv, R3),
            self.legacy,
        ):
            check()
            result = invoke(user_step, self.work, self.env)
            self.assertEqual((result.returncode, result.stdout.splitlines(), self.bash_env.read_bytes()), (0, expected, before))

    def test_failed_install_then_execute(self):
        leftover = self.work / "partial venv"
        for env in (dict(PARAM_PYTHON_PATH=self.base, PARAM_VENV_PATH=leftover), dict(PARAM_PYTHON_PATH=self.base)):
            result = self.install("0.0.0", **env)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("pip exited ", result.stderr)
            if "PARAM_VENV_PATH" in env:
                self.assertTrue((leftover / "bin/python").exists())
                for index in (0, 1):
                    result, events, fallback = self.run_step(index, venv_path=leftover)
                    self.assertEqual((result.returncode, result.stdout, result.stderr, events, fallback),
                                     (2, "", "yamllint Orb: environment: could not import yamllint in the selected Python; "
                                      "yamllint was not run\n", [], []))
            else:
                self.selected(dict(python_path=self.base), self.base, self.base.parent.parent, R1)


if __name__ == "__main__":
    unittest.main()

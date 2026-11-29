#!/usr/bin/env python3
"""#5567: exercise the public execute body with separate lint and output-helper Pythons."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

import pathspec
import yaml
import yamllint


HERE = Path(__file__).resolve().parent
output = runpy.run_path(str(HERE / "test-output-file.py"))
base_at = runpy.run_path(str(HERE / "test-create-venv.py"))["base_at"]
EXECUTE = output["EXECUTE"]
BASH = output["BASH"]
PHASES = ("prepare", "forward", "finalize")

# Only installed in this suite's temporary Python prefixes. Inspect the modules
# at exit: importing select in the observer would mask a missing -I in the helper.
PROBE = '''import atexit, os, sys

def record(directory):
    args = sys.orig_argv[1:]
    if sys.argv[0] == "-c" and sys.argv[1:2] in (["prepare"], ["forward"], ["finalize"]):
        action = sys.argv[1]
    elif args[:3] == ["-I", "-m", "yamllint"] or args[:2] == ["-m", "yamllint"]:
        if sys.argv[1:] == ["--version"]:
            action = "version"
        else:
            action = "listing" if "--list-files" in sys.argv[1:] else "lint"
    elif sys.prefix == os.environ["SAVE_HELPER_PREFIX"]:
        action = "other helper invocation"
    else:
        return

    def finished():
        data = dict(action=action, executable=sys.executable, prefix=sys.prefix, isolated=sys.flags.isolated)
        if action in ("prepare", "forward", "finalize"):
            data["origins"] = {name: getattr(getattr(sys.modules.get(name), "__spec__", None), "origin", None)
                               for name in ("os", "select", "stat", "sys")}
        else:
            data["yamllint"] = getattr(sys.modules.get("yamllint"), "__file__", None)
        import json
        with open(os.path.join(directory, str(os.getpid()) + ".json"), "x") as log:
            json.dump(data, log)
    atexit.register(finished)

if os.environ.get("SAVE_TRACE_DIR"):
    record(os.environ["SAVE_TRACE_DIR"])
'''


class SavedRoutes(output["SaveChecks"]):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory(prefix="orb save routes ")
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        selected, _ = base_at(root / "selected base")
        helper, _ = base_at(root / "output helper")
        cls.helper = helper.with_name("python3")
        cls.helper.symlink_to(helper.name)
        cls.pythons = {"R1": selected}
        setup_env = {k: v for k, v in os.environ.items()
                     if not k.startswith(("PIP_", "PARAM_", "SAVE_")) and k not in ("BASH_ENV", "ENV", "CDPATH")}
        # R2 uses the Orb's creator. R3 and the controlled body use user-created venvs.
        for route in ("R2", "R3", "controlled"):
            prefix = root / route
            if route == "R2":
                args = [BASH, EXECUTE.with_name("create-venv.sh")]
            else:
                args = [selected, "-I", "-m", "venv", "--without-pip", prefix]
            subprocess.run(args, env=dict(setup_env, PARAM_PYTHON_PATH=str(selected), PARAM_VENV_PATH=str(prefix)),
                           check=True, stdout=subprocess.PIPE, timeout=90)
            cls.pythons[route] = prefix / "bin/python"

        for name, python in {**cls.pythons, "helper": cls.helper}.items():
            site = Path(subprocess.check_output([python, "-I", "-c",
                        "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True).strip())
            if not site.resolve().is_relative_to(python.parent.parent):
                raise RuntimeError(f"Fixture site outside private prefix: {site}")
            site.mkdir(parents=True, exist_ok=True)
            # A distro may provide its own sitecustomize earlier on sys.path.
            (site / "orb_save_observer.py").write_text(PROBE, encoding="utf-8")
            (site / "orb-save-observer.pth").write_text("import orb_save_observer\n", encoding="utf-8")
            if name == "controlled":
                package = site / "yamllint"
                package.mkdir()
                (package / "__init__.py").touch()
                # Keep the environment's version check separate from the body fault.
                (package / "__main__.py").write_text(
                    'import sys\nif sys.argv[1:] == ["--version"]:\n    print("yamllint fixture")\n    sys.exit(0)\n'
                    + output["BODY"], encoding="utf-8")
            elif name != "helper":
                # Use the matrix's installed upstream and dependencies, including its data files.
                for module in (yamllint, yaml, pathspec):
                    shutil.copytree(Path(module.__file__).parent, site / module.__name__,
                                    ignore=shutil.ignore_patterns("__pycache__"))

        cls.helper_origins = json.loads(subprocess.check_output([cls.helper, "-I", "-c",
            'import json, os, select, stat, sys; print(json.dumps({m.__name__: m.__spec__.origin '
            'for m in (os, select, stat, sys)}))'], text=True))

    def setUp(self):
        super().setUp()
        self.decoy = self.base / "path-yamllint-called"
        self.shadow = self.base / "cwd-select-loaded"
        (self.bin / "yamllint").write_text('#!/bin/sh\necho called >> "$SAVE_DECOY"\nexit 93\n')
        (self.bin / "python3").unlink()
        (self.work / "select.py").write_text(
            'import os\nopen(os.environ["SAVE_SHADOW"], "ab").close()\nraise RuntimeError("loaded cwd select.py")\n')
        self.env.update(PATH=os.pathsep.join((str(self.bin), str(self.helper.parent))), PYTHONPATH=str(self.work),
                        SAVE_DECOY=str(self.decoy), SAVE_SHADOW=str(self.shadow),
                        SAVE_HELPER_PREFIX=str(self.helper.parent.parent))

    def select_route(self, route):
        self.route = route
        self.python = self.pythons[route]
        self.env.update(PARAM_PYTHON_PATH=str(self.python) if route == "R1" else "",
                        PARAM_VENV_PATH="" if route == "R1" else str(self.python.parent.parent))

    def run_orb(self, script=EXECUTE, **options):
        with tempfile.TemporaryDirectory(dir=self.base) as trace:
            result = super().run_orb(script, SAVE_TRACE_DIR=trace, **options)
            self.events = [json.loads(path.read_text()) for path in sorted(Path(trace).glob("*.json"))]
        params = self.environment({k: v for k, v in options.items() if k == "PATH" or k.startswith("PARAM_")})
        value = params["PARAM_OUTPUT_FILE"]
        target = self.work / value
        saved = target.read_bytes() if value and target.is_file() else None
        print(json.dumps(dict(test=self._testMethodName, route=self.route, target=params["PARAM_TARGETS"],
                              listing=params["PARAM_LIST_FILES"], output_file=value, body_status=options.get("BODY_STATUS"),
                              path_python3=shutil.which("python3", path=params["PATH"]),
                              path_yamllint_called=self.decoy.exists(), cwd_select_loaded=self.shadow.exists(),
                              exit=result.returncode, stdout_bytes=len(result.stdout) if result.stdout is not None else None,
                              saved_bytes=len(saved) if saved is not None else None, stdout_sha256=hashlib.sha256(result.stdout).hexdigest()
                              if result.stdout is not None else None, stderr=result.stderr.decode(errors="backslashreplace"),
                              saved_sha256=hashlib.sha256(saved).hexdigest() if saved is not None else None,
                              events=self.events)), flush=True)
        self.assertFalse(self.decoy.exists(), "executed the PATH yamllint")
        self.assertFalse(self.shadow.exists(), "loaded select.py from the working directory")
        return result

    def require_launches(self, helper_phases, body=None):
        actions = ["version", *helper_phases] + ([body] if body else [])
        self.assertCountEqual([row["action"] for row in self.events], actions)
        for row in self.events:
            is_helper = row["action"] in PHASES
            python = self.helper if is_helper else self.python
            self.assertEqual(row["executable"], str(python))
            self.assertEqual(row["prefix"], str(python.parent.parent))
            self.assertEqual(row["isolated"], 1)
            if is_helper:
                self.assertEqual(row["origins"], self.helper_origins)
            else:
                self.assertIn(self.python.parent.parent, Path(row["yamllint"]).resolve().parents)

    def test_real_lint_and_listing(self):
        self.assertEqual(shutil.which("python3", path=self.env["PATH"]), str(self.helper))
        # If select is loadable, the same decoy really does intercept an unisolated import.
        control = subprocess.run([self.helper, "-c", "import select"], cwd=self.work, env=self.env,
                                 capture_output=True, timeout=30)
        if self.helper_origins["select"] not in ("built-in", "frozen"):
            self.assertNotEqual(control.returncode, 0)
            self.assertTrue(self.shadow.is_file(), control.stderr)
            self.shadow.unlink()
        else:
            self.assertEqual(control.returncode, 0, control.stderr)
            self.assertFalse(self.shadow.exists())
        for route in ("R1", "R2", "R3"):
            self.select_route(route)
            self.assertFalse(self.helper.samefile(self.python))
            self.assertNotEqual(self.helper.parent.parent, self.python.parent.parent)
            for mode, target, args, params in (
                ("lint", "warning.yml", ["--config-file", "settings file.yml"], dict(PARAM_CONFIG_FILE="settings file.yml")),
                ("listing", "日本語 ファイル.yml", ["--list-files"], dict(PARAM_LIST_FILES="true")),
            ):
                with self.subTest(route=route, mode=mode):
                    direct = subprocess.run([self.python, "-I", "-m", "yamllint", *args, "--", target],
                                            cwd=self.work, env=self.env, capture_output=True, check=True, timeout=30)
                    self.assertTrue(direct.stdout)
                    destination = self.results / f"{route}-{mode}.txt"
                    result = self.run_orb(PARAM_TARGETS=target, PARAM_OUTPUT_FILE=str(destination), **params)
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (0, direct.stdout, direct.stderr))
                    self.require_saved(destination, direct.stdout)
                    self.require_no_temporaries()
                    self.require_launches(PHASES, mode)

    def test_save_enabled_and_disabled_without_path_python3(self):
        self.env["PATH"] = str(self.bin)
        self.assertIsNone(shutil.which("python3", path=self.env["PATH"]))
        for route in ("R1", "R2", "R3"):
            with self.subTest(route=route):
                self.select_route(route)
                before = self.entries()
                destination = self.results / (route + ".txt")
                refused = self.run_orb(PARAM_TARGETS="clean.yml", PARAM_OUTPUT_FILE=str(destination))
                self.require_not_started(refused, before, b"python3 was not found on PATH")
                self.require_unsaved(destination)
                self.require_launches(())
                ok = self.run_orb(PARAM_TARGETS="clean.yml", PARAM_OUTPUT_FILE="")
                self.assertEqual((ok.returncode, ok.stdout, ok.stderr), (0, b"", b""))
                self.assertEqual(self.entries(), before)
                self.require_launches((), "lint")

    def test_binary_stdout_and_separate_stderr(self):
        self.select_route("controlled")
        for mode in ("lint", "listing"):
            with self.subTest(mode=mode):
                self.env["PARAM_LIST_FILES"] = "true" if mode == "listing" else "false"
                self.check_bytes_case(0)
                self.require_launches(PHASES, mode)
                (self.results / "bytes-0.txt").unlink()

    def test_refusals_before_the_body(self):
        existing = self.results / "existing.txt"
        existing.write_bytes(b"keep original\n")
        (self.work / "alias").symlink_to("listing")
        cases = ((str(existing), "already exists as a regular file", "clean.yml", ""),
                 ("alias/sub/../new.txt", "inside the target directory", "listing", ""),
                 ("absent.yml", "same path as the target", "absent.yml", ""),
                 ("config.yml", "same path as config_file", "clean.yml", "config.yml"))
        for route in ("R1", "R2", "R3"):
            self.select_route(route)
            for path, reason, target, config in cases:
                with self.subTest(route=route, destination=path):
                    before = self.entries()
                    result = self.run_orb(PARAM_TARGETS=target, PARAM_CONFIG_FILE=config, PARAM_OUTPUT_FILE=path)
                    self.require_not_started(result, before, reason.encode())
                    self.assertEqual(len(self.diagnostics(result.stderr)), 1)
                    self.assertEqual(existing.read_bytes(), b"keep original\n")
                    self.require_launches(("prepare",))

    def test_body_status_precedes_save_and_forward_failures(self):
        self.select_route("controlled")
        for status in (0, 1, 17):
            for fault in ("none", "save", "log", "both"):
                with self.subTest(body_status=status, fault=fault):
                    self.check_fault(status, fault)
                    self.require_launches(PHASES, "lint")


if __name__ == "__main__":
    unittest.main()

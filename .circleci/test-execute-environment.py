#!/usr/bin/env python3
"""L1 calls to the execute environment probe and the actual lint step."""
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


HERE = Path(__file__).resolve().parent
EXECUTE = HERE.parent / "src/scripts/execute.sh"
BASH = shutil.which("bash")
base_at = runpy.run_path(str(HERE / "test-create-venv.py"))["base_at"]
ORB = "yamllint Orb: "
CLI = '''import os, sys
with open(os.environ["L1_EXEC_EVENTS"], "a") as events:
    if sys.argv[1:] == ["--version"]:
        print("version", file=events)
        print("yamllint fixture")
        sys.exit(int(os.environ.get("L1_EXEC_VERSION_EXIT", "0")))
    print("module-lint", file=events)
    sys.exit(91)
'''


def add_yamllint(python):
    site = subprocess.check_output([python, "-I", "-c",
                                    "import site; print(site.getsitepackages()[0])"], text=True).strip()
    package = Path(site) / "yamllint"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "__main__.py").write_text(CLI, encoding="utf-8")
    return package


def shell(path, source):
    path.write_text("#!/bin/sh\n" + source + "\n", encoding="utf-8")
    path.chmod(0o755)


class ExecuteEnvironment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory(prefix="orb execute ")
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.base, _ = base_at(cls.root / "base")
        cls.base_package = add_yamllint(cls.base)
        cls.venv = cls.root / "good venv"
        cls.make_venv(cls.venv)
        add_yamllint(cls.venv / "bin/python")

    @classmethod
    def make_venv(cls, path, *options):
        subprocess.run([cls.base, "-I", "-m", "venv", "--without-pip", *options, path],
                       check=True, capture_output=True, timeout=30)

    def setUp(self):
        temp = TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.bin = self.work / "decoys"
        self.bin.mkdir()
        self.events = self.work / "events"
        shell(self.bin / "yamllint", 'echo path-lint >> "$L1_EXEC_EVENTS"\nexit 19')
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("PARAM_", "L1_EXEC_")) and k not in {"ENV", "BASH_ENV", "CDPATH"}}
        self.env.update(PATH=str(self.bin) + os.pathsep + self.env["PATH"],
                        PARAM_CONFIG_FILE="", PARAM_TARGETS="sample.yml", L1_EXEC_EVENTS=str(self.events))
        (self.work / "sample.yml").write_text("---\nok: true\n", encoding="utf-8")
        self.existing = self.work / "existing.log"
        self.existing.write_text("keep\n", encoding="utf-8")

    def check(self, case, *, body=False, targets=(), public=False, reason=None, stage="environment",
              version=False, lint=False, **settings):
        env = dict(self.env, **{k: str(v) for k, v in settings.items()})
        args = [BASH, EXECUTE]
        if not public:
            args += ["--execute"] if body else ["--check-environment", *targets]
        self.events.write_text("", encoding="utf-8")
        result = subprocess.run(args, cwd=self.work, env=env, capture_output=True, text=True, timeout=20)
        calls = self.events.read_text(encoding="utf-8").splitlines()
        stderr = result.stderr.splitlines()
        expected_status = 2 if reason else 19 if lint else 0
        expected_diagnostic = (ORB + stage + ": " + reason + "; yamllint was not run"
                               if reason and stage in ("environment", "placement") else reason)
        data = dict(case=case, entry="public body" if public else "body" if body else "probe",
                    inputs=settings, probe_targets=list(targets), calls=calls,
                    status=result.returncode, stderr=stderr, expected_status=expected_status,
                    expected_diagnostic=expected_diagnostic)
        print("L1 " + json.dumps(data, default=str, ensure_ascii=True).replace(str(self.root), "<tmp>"))
        self.assertEqual(result.returncode, expected_status, data)
        self.assertEqual(stderr, [expected_diagnostic] if reason else [], data)
        self.assertEqual(result.stdout, "", data)
        self.assertEqual(calls, (["version"] if version else []) + (["path-lint"] if lint else []), data)
        if not body and stage == "environment" and reason:
            self.events.write_text("", encoding="utf-8")
            display = subprocess.run([BASH, EXECUTE.with_name("show-version.sh")], cwd=self.work, env=env,
                                     capture_output=True, text=True, timeout=20)
            displayed = self.events.read_text(encoding="utf-8").splitlines()
            print(json.dumps(dict(case=case, entry="display", exit=display.returncode,
                                  stderr=display.stderr.splitlines(), calls=displayed), default=str))
            self.assertEqual((display.returncode, display.stdout, display.stderr.splitlines(), displayed),
                             (2, "", [expected_diagnostic], ["version"] if version else []), data)
        self.assertEqual(self.existing.read_text(encoding="utf-8"), "keep\n")
        self.assertEqual(list(self.work.glob(".yamllint-orb-output-*.tmp")), [])

    def test_base_identity_and_explicit_venv_python(self):
        alias = self.work / "base alias"
        alias.symlink_to(self.base)
        wrapper = self.work / "shim"
        shell(wrapper, "exec " + shlex.quote(str(self.base)) + ' "$@"')
        silent = self.work / "silent"
        shell(silent, "exit 0")
        self.check("real base", PARAM_PYTHON_PATH=self.base, version=True)
        self.check("placement is only for venv_path", PARAM_PYTHON_PATH=self.base, targets=(self.root,), version=True)
        self.check("link to base executable", PARAM_PYTHON_PATH=alias, version=True)
        self.check("forwarding shim", PARAM_PYTHON_PATH=wrapper,
                   reason="python_path does not match the running Python executable")
        self.check("file which exits zero", PARAM_PYTHON_PATH=silent,
                   reason="could not verify the identity of the selected Python environment")
        self.check("explicit venv Python", PARAM_PYTHON_PATH=self.venv / "bin/python",
                   reason="python_path selects a venv; a base Python is required")

    def test_venv_identity_and_package_origin(self):
        self.check("real venv", PARAM_VENV_PATH=self.venv, version=True)
        self.check("base prefix used as venv", PARAM_VENV_PATH=self.base.parent.parent,
                   reason="venv_path selects a base Python (sys.prefix equals sys.base_prefix)")
        wrong = self.work / "wrong prefix"
        (wrong / "bin").mkdir(parents=True)
        shell(wrong / "bin/python", "exec " + shlex.quote(str(self.venv / "bin/python")) + ' "$@"')
        self.check("different venv prefix", PARAM_VENV_PATH=wrong, reason="sys.prefix does not match venv_path")
        inherited = self.work / "inherited"
        self.make_venv(inherited, "--system-site-packages")
        interpreter = inherited / "bin/python"
        actual = subprocess.check_output([interpreter, "-I", "-c", "import yamllint; print(yamllint.__file__)"],
                                         text=True).strip()
        self.assertEqual(Path(actual).resolve().parent, self.base_package)
        self.check("only inherited package", PARAM_VENV_PATH=inherited, reason="yamllint is outside the selected venv")
        inside = add_yamllint(interpreter)
        self.check("own package with inheritance enabled", PARAM_VENV_PATH=inherited, version=True)
        shutil.rmtree(inside)
        inside.symlink_to(self.base_package, target_is_directory=True)
        self.check("package symlink escapes venv", PARAM_VENV_PATH=inherited,
                   reason="yamllint is outside the selected venv")

    def test_invalid_paths_and_unusable_interpreters(self):
        self.check("both paths", PARAM_PYTHON_PATH="bad", PARAM_VENV_PATH="also missing",
                   reason="python_path and venv_path cannot both be non-empty")
        self.check("relative Python", PARAM_PYTHON_PATH="./python", reason="python_path must be absolute")
        for variable in ("PARAM_PYTHON_PATH", "PARAM_VENV_PATH"):
            for suffix in ("\n", "\r"):
                self.check(variable + " control " + repr(suffix), **{variable: str(self.work) + suffix},
                           reason="python_path and venv_path must not contain LF or CR")
        self.check("missing venv", PARAM_VENV_PATH="absent", reason="venv_path does not name an accessible directory")
        self.check("missing Python", PARAM_PYTHON_PATH=self.work / "absent",
                   reason="selected Python is missing or not executable")
        noexec = self.work / "non-executable"
        (noexec / "bin").mkdir(parents=True)
        self.check("missing venv interpreter", PARAM_VENV_PATH=noexec, reason="selected Python is missing or not executable")
        executable = noexec / "bin/python"
        executable.write_text("exit 0\n", encoding="utf-8")
        self.check("non-executable Python", PARAM_PYTHON_PATH=executable,
                   reason="selected Python is missing or not executable")
        self.check("non-executable venv interpreter", PARAM_VENV_PATH=noexec,
                   reason="selected Python is missing or not executable")

    def test_import_and_cli_failures(self):
        empty = self.work / "empty"
        self.make_venv(empty)
        (self.work / "yamllint.py").write_text("raise RuntimeError('cwd decoy')\n", encoding="utf-8")
        self.check("absent module despite cwd and PYTHONPATH decoys", PARAM_VENV_PATH=empty, PYTHONPATH=self.work,
                   reason="could not import yamllint in the selected Python")
        empty_base, _ = base_at(self.work / "another base")
        self.check("base cannot import yamllint", PARAM_PYTHON_PATH=empty_base,
                   reason="could not import yamllint in the selected Python")
        for key, value in (("PARAM_PYTHON_PATH", self.base), ("PARAM_VENV_PATH", self.venv)):
            self.check(key + " CLI exits 17", **{key: value}, L1_EXEC_VERSION_EXIT=17, version=True,
                       reason="could not start yamllint in the selected Python")

    def test_relative_literal_and_physical_venv(self):
        for name in ("-", "  $HOME ~ [*] $(touch expanded)  "):
            (self.work / name).symlink_to(self.venv, target_is_directory=True)
            self.check("literal " + name, PARAM_VENV_PATH=name, version=True)
        self.assertFalse((self.work / "expanded").exists())
        nested = self.work / "real/nested"
        nested.mkdir(parents=True)
        (self.work / "symlink").symlink_to(nested, target_is_directory=True)
        (nested.parent / "env").symlink_to(self.venv, target_is_directory=True)
        self.check("venv via symlink before ..", PARAM_VENV_PATH="symlink/../env", version=True)

    def test_directory_placement_and_ignore(self):
        project = self.work / "project"
        nested = project / "nested"
        nested.mkdir(parents=True)
        venv = project / ".venv"
        self.make_venv(venv)
        add_yamllint(venv / "bin/python")
        elsewhere = self.work / "elsewhere"
        (elsewhere / "child").mkdir(parents=True)
        (elsewhere / "via").symlink_to(nested, target_is_directory=True)
        (project / "out").symlink_to(elsewhere / "child", target_is_directory=True)
        (self.work / "project alias").symlink_to(project, target_is_directory=True)
        (self.work / "venv alias").symlink_to(venv, target_is_directory=True)
        input_data = {"PARAM_VENV_PATH": "venv alias", "PARAM_CONFIG_DATA": "{extends: default, ignore: .venv/}",
                      "PARAM_OUTPUT_FILE": "existing.log"}
        self.check("direct placement rejects physical ancestor", targets=("sample.yml", "elsewhere/via/.."), version=True,
                   stage="placement", reason="venv_path is inside target directory 'elsewhere/via/..'", **input_data)
        self.check("direct placement accepts file and unrelated directory", targets=("sample.yml", "project/out/.."),
                   version=True, **input_data)
        for targets, offending in (("", "."), ("\n\n", "."), ("project/.venv", "project/.venv"),
                                  ("sample.yml\n\nelsewhere/via/..", "elsewhere/via/.."),
                                  ("project alias", "project alias"), ("project", "project")):
            self.check("contains selected venv " + repr(targets), body=True, version=True, stage="placement",
                       reason="venv_path is inside target directory " + repr(offending),
                       PARAM_TARGETS=targets, **input_data)
        near = self.work / "pro"
        near.mkdir()
        for targets in ("sample.yml", "pro", "project/out/..", "project/.venv/bin"):
            self.check("outside target " + targets, body=True, version=True, stage="output_file",
                       reason=ORB + "output_file: rejected: 'existing.log' already exists as a regular file; "
                                  "existing entries are never replaced; yamllint was not run",
                       PARAM_TARGETS=targets, **input_data)

    def test_body_reports_first_error_only(self):
        values = dict(PARAM_CONFIG_FILE="lint.yml", PARAM_CONFIG_DATA="default", PARAM_STRICT="wrong",
                      PARAM_TARGETS="-", PARAM_PYTHON_PATH=self.base, PARAM_VENV_PATH=self.venv,
                      PARAM_OUTPUT_FILE="existing.log")
        self.check("config before strict, dash, environment and output", body=True, stage="legacy",
                   reason=ORB + "config_file and config_data cannot both be non-empty.", **values)
        values["PARAM_CONFIG_FILE"] = ""
        self.check("strict before dash and environment", body=True, stage="legacy", reason="Invalid strict value: wrong",
                   **values)
        values["PARAM_STRICT"] = "false"
        self.check("dash before environment", body=True, stage="legacy",
                   reason=ORB + "standalone '-' is not supported in targets; use './-' for a file named '-'.", **values)
        values["PARAM_TARGETS"] = str(self.root)
        self.check("environment before placement and output", body=True,
                   reason="python_path and venv_path cannot both be non-empty", **values)
        values["PARAM_PYTHON_PATH"] = ""
        self.check("CLI failure before placement and output", body=True, version=True,
                   reason="could not start yamllint in the selected Python", L1_EXEC_VERSION_EXIT=17, **values)
        self.check("placement before output", body=True, version=True, stage="placement",
                   reason="venv_path is inside target directory " + repr(str(self.root)), **values)
        values["PARAM_TARGETS"] = "sample.yml"
        self.check("output before lint", body=True, version=True, stage="output_file",
                   reason=ORB + "output_file: rejected: 'existing.log' already exists as a regular file; "
                              "existing entries are never replaced; yamllint was not run", **values)

    def test_no_selection_keeps_legacy_path(self):
        self.check("no selection needs no Python", PATH=self.bin)
        self.check("public step receives empty defaults", public=True, body=True, PATH=self.bin, lint=True,
                   PARAM_PYTHON_PATH="", PARAM_VENV_PATH="")
        self.check("default body reaches PATH lint", body=True, PATH=self.bin, lint=True)
        self.check("implicit target with unselected venv", body=True, PARAM_TARGETS=str(self.root),
                   VIRTUAL_ENV=self.venv, PATH=self.bin, lint=True)


if __name__ == "__main__":
    unittest.main()

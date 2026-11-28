#!/usr/bin/env python3
"""L1 checks of the actual install script with isolated pip and CLI test doubles."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
import unittest


INSTALL = Path(__file__).resolve().parents[1] / "src/scripts/install.sh"
ORBP = "yamllint Orb: install: "
# Record only arguments and isolation of the test double, never its environment.
DOUBLE = '''
import json, os, sys
with open(os.environ["R1_TEST_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps([__package__, sys.flags.isolated, *sys.argv[1:]]) + "\\n")
if __package__ == "pip":
    print("fixture pip output", file=sys.stderr)
    sys.exit(int(os.environ.get("R1_TEST_PIP_EXIT", "0")))
print(os.environ.get("R1_TEST_REPORTED", "yamllint 1.37.1"))
sys.exit(int(os.environ.get("R1_TEST_CLI_EXIT", "0")))
'''


class InstallPythonPath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A real, unmanaged CPython base. Using a venv here would test a refusal.
        temp = TemporaryDirectory(prefix="orb r1 ")
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        prefix = cls.root / "base with spaces"
        cls.python = prefix / "bin/python3"
        cls.python.parent.mkdir(parents=True)
        shutil.copy2(Path(sys._base_executable).resolve(), cls.python)
        lib = prefix / sys.platlibdir
        lib.mkdir()
        for shared in (Path(sys.base_prefix) / sys.platlibdir).glob("libpython*"):
            (lib / shared.name).symlink_to(shared)
        stdlib = Path(sysconfig.get_path("stdlib"))
        cls.stdlib = lib / stdlib.name
        shutil.copytree(stdlib, cls.stdlib, ignore=shutil.ignore_patterns(
            "site-packages", "dist-packages", "__pycache__", "test", "tests", "EXTERNALLY-MANAGED"))
        meta = subprocess.check_output([cls.python, "-I", "-c",
            'import json,sys,sysconfig; print(json.dumps([sys.prefix,sys.base_prefix,sysconfig.get_path("purelib"),sysconfig.get_path("stdlib")]))'],
            text=True)
        actual, base, site, standard = map(Path, json.loads(meta))
        if actual != base or actual.resolve() != prefix.resolve() or not site.is_relative_to(prefix) or standard != cls.stdlib:
            raise RuntimeError("Temporary interpreter did not select its own base prefix")
        site.mkdir(parents=True, exist_ok=True)
        try:
            from pip._vendor import packaging
        except ImportError:
            import packaging
        shutil.copytree(Path(packaging.__file__).parent, site / "packaging")
        for module in ("pip", "yamllint"):
            package = site / module
            package.mkdir()
            (package / "__init__.py").touch()
            (package / "__main__.py").write_text(DOUBLE, encoding="utf-8")

    def setUp(self):
        temp = TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.log = self.work / "calls"
        self.environment = {k: v for k, v in os.environ.items()
                            if not k.startswith(("PARAM_", "PIP_", "R1_TEST_")) and k not in ("BASH_ENV", "ENV")}
        self.environment.update(PARAM_VERSION="", PARAM_PYTHON_PATH=str(self.python), R1_TEST_LOG=str(self.log))

    def run_install(self, **changes):
        self.log.write_text("")
        env = self.environment.copy()
        env.update(changes)
        result = subprocess.run(["bash", str(INSTALL)], cwd=self.work, env=env, text=True, capture_output=True)
        # Keep one record per input in the suite log, including successful subtests.
        inputs = {"version": env["PARAM_VERSION"], "python_path": env.get("PARAM_PYTHON_PATH")}
        inputs.update({key: value for key, value in changes.items()
                       if key.startswith(("PIP_", "R1_TEST_")) and key != "R1_TEST_REAL"})
        print(json.dumps({"test": self.id().rsplit(".", 1)[-1], "inputs": inputs, "exit": result.returncode}))
        return result

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def refused(self, reason, **changes):
        result = self.run_install(**changes)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(any(line.startswith(ORBP) and reason in line and line.endswith("yamllint was not run")
                            for line in result.stderr.splitlines()), result.stderr)
        self.assertEqual(self.calls(), [])

    def test_r0_default_and_pinned(self):
        executable = self.work / "python"
        executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$R1_TEST_LOG"\nexit 31\n')
        executable.chmod(0o755)
        del self.environment["PARAM_PYTHON_PATH"]   # direct callers from before this change
        for forwarded in ({}, {"PARAM_PYTHON_PATH": ""}):
            for version in ("", "1.37.1"):
                with self.subTest(forwarded=forwarded, version=version):
                    result = self.run_install(PATH=str(self.work) + os.pathsep + os.environ["PATH"],
                                              PARAM_VERSION=version, PIP_TARGET="legacy-setting", **forwarded)
                    self.assertEqual(result.returncode, 31)
                    self.assertEqual(self.log.read_text().splitlines(),
                                     ["-m", "pip", "install", "yamllint" + ("==" + version if version else "")])

    def test_r1_default_and_pinned(self):
        for version in ("", "1.37.1", "1.37.1.0", "1.37.*"):
            with self.subTest(version=version):
                result = self.run_install(PARAM_VERSION=version)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.calls(), [["pip", 1, "install", "yamllint" + ("==" + version if version else "")],
                                                ["yamllint", 1, "--version"]])
                self.assertIn("yamllint 1.37.1", result.stdout)

    def test_paths_are_literal_and_executable(self):
        plain = self.work / "not executable"
        plain.touch()
        for path in ("python3", str(self.python) + "\n", str(self.python) + "\r",
                     str(self.work / "missing"), str(plain), str(self.work)):
            with self.subTest(path=path):
                self.refused("python_path", PARAM_PYTHON_PATH=path)
        link = self.work / "python link $HOME"
        link.symlink_to(self.python)
        self.assertEqual(self.run_install(PARAM_PYTHON_PATH=str(link)).returncode, 0)

    def test_wrapper_and_unverifiable_executable(self):
        for name, body in (("forward", 'exec "$R1_TEST_REAL" "$@"'), ("no-output", "exit 0"), ("nonzero", "exit 3")):
            with self.subTest(wrapper=name):
                wrapper = self.work / name
                wrapper.write_text("#!/bin/sh\n" + body + "\n")
                wrapper.chmod(0o755)
                self.refused("python_path", PARAM_PYTHON_PATH=str(wrapper), R1_TEST_REAL=str(self.python))

    def test_explicit_venv_python_even_when_symlinked_to_base(self):
        venv = self.work / "venv"
        subprocess.run([self.python, "-I", "-m", "venv", "--without-pip", "--symlinks", str(venv)], check=True)
        selected = venv / "bin/python"
        self.assertTrue(selected.samefile(self.python))
        self.refused("selects a venv", PARAM_PYTHON_PATH=str(selected))

    def test_managed_marker_precedes_pip_environment(self):
        marker = self.stdlib / "EXTERNALLY-MANAGED"
        marker.write_text("[externally-managed]\n")
        self.addCleanup(marker.unlink)
        for settings in ({}, {"PIP_PYTHON": "elsewhere"}):
            with self.subTest(settings=settings):
                self.refused("externally managed", **settings)
                self.assertEqual(marker.read_text(), "[externally-managed]\n")

    def test_pip_destination_environment(self):
        for variable in ("PIP_TARGET", "PIP_PREFIX", "PIP_ROOT", "PIP_PYTHON"):
            for value in (str(self.work / "elsewhere"), ""):
                with self.subTest(variable=variable, value=value):
                    self.refused(variable, **{variable: value})
        self.assertFalse((self.work / "elsewhere").exists())

    def test_pip_user_boolean(self):
        for value in ("1", "y", "YES", "t", "TrUe", "ON"):
            with self.subTest(value=value):
                self.refused("PIP_USER", PIP_USER=value)
        for value in ("", "0", "n", "NO", "f", "False", "off"):
            with self.subTest(value=value):
                result = self.run_install(PIP_USER=value)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_pip_failure_keeps_its_status_and_output(self):
        result = self.run_install(R1_TEST_PIP_EXIT="37")
        self.assertEqual(result.returncode, 37)
        self.assertIn("fixture pip output", result.stderr)
        self.assertIn(ORBP + "pip exited 37", result.stderr)
        self.assertEqual(self.calls(), [["pip", 1, "install", "yamllint"]])

    def test_post_install_cli_must_start(self):
        result = self.run_install(R1_TEST_CLI_EXIT="41")
        self.assertEqual(result.returncode, 2)
        self.assertIn(ORBP + "post-install CLI", result.stderr)
        self.assertEqual(self.calls()[-1], ["yamllint", 1, "--version"])

    def test_cli_report_must_satisfy_the_requirement(self):
        for output in ("yamllint 1.38.0", "unexpected 1.37.1", "", "yamllint 1.37.1\nextra"):
            with self.subTest(output=output):
                result = self.run_install(PARAM_VERSION="1.37.1", R1_TEST_REPORTED=output)
                self.assertEqual(result.returncode, 2)
                self.assertIn(ORBP + "CLI version", result.stderr)


if __name__ == "__main__":
    unittest.main()

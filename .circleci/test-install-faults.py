#!/usr/bin/env python3
"""M-c and design §17. Drive the candidate scripts with private CPython prefixes."""
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "src/scripts"
INSTALL = SCRIPTS / "install.sh"
EXECUTE = SCRIPTS / "execute.sh"
BASH = shutil.which("bash")
fixture = runpy.run_path(str(HERE / "test-create-venv.py"))
PIP = """import os,sys
with open(os.environ["PHASE4_CALLS"], "a") as f: print("pip", *sys.argv[1:], file=f)
sys.exit(int(os.environ.get("PHASE4_PIP_EXIT", "0")))
"""
CLI = """import os,sys
with open(os.environ["PHASE4_CALLS"], "a") as f: print("cli", *sys.argv[1:], file=f)
if os.environ.get("PHASE4_MISSING_DEP"):
    import missing_phase4_test_dependency
print("yamllint " + os.environ.get("PHASE4_CLI_VERSION", "1.38.0"))
"""


def module(python, name, body):
    site = subprocess.check_output([python, "-I", "-c", "import site; print(site.getsitepackages()[0])"], text=True)
    package = Path(site.strip()) / name
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    (package / "__main__.py").write_text(body)
    return package


class InstallFaults(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="orb-install-fault-")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.python, self.stdlib = fixture["base_at"](self.work / "base")
        self.pip_package = module(self.python, "pip", PIP)
        try:
            from pip._vendor import packaging
        except ImportError:
            import packaging
        shutil.copytree(Path(packaging.__file__).parent, self.pip_package.parent / "packaging")
        module(self.python, "yamllint", CLI)
        self.tools = self.work / "commands"
        self.tools.mkdir()
        fixture["shell_program"](self.tools / "yamllint", 'echo decoy >> "$PHASE4_CALLS"\nexit 79')
        self.calls = self.work / "calls"
        self.bash_env = self.work / "job-env"
        self.bash_env.write_text("export PHASE4_USER=preserved\n")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("PARAM_", "PIP_", "PHASE4_")) and k not in {"BASH_ENV", "ENV", "CDPATH", "VIRTUAL_ENV"}}
        self.env.update(PATH=str(self.tools) + os.pathsep + self.env["PATH"], BASH_ENV=str(self.bash_env),
                        PARAM_VERSION="1.38.0", PARAM_CONFIG_FILE="", PARAM_TARGETS="input.yml",
                        PARAM_PYTHON_PATH=str(self.python), PARAM_VENV_PATH="", PHASE4_CALLS=str(self.calls))
        (self.work / "input.yml").write_text("---\nkey: value\n")

    def call(self, script, *args, **params):
        self.calls.write_text("")
        result = subprocess.run([BASH, script, *args], cwd=self.work, text=True, capture_output=True,
                                env={**self.env, **{k: str(v) for k, v in params.items()}}, timeout=45)
        calls = self.calls.read_text().splitlines()
        self.assertEqual(self.bash_env.read_text(), "export PHASE4_USER=preserved\n")
        print(json.dumps(dict(case=self._testMethodName, entry=Path(script).name, inputs=params, calls=calls,
                              exit=result.returncode, stdout=result.stdout, stderr=result.stderr), default=str))
        return result, calls

    def venv(self, name, *args):
        directory = self.work / name
        subprocess.run([self.python, "-I", "-m", "venv", "--without-pip", *args, directory], check=True)
        return directory

    def mutation(self, before, after):
        src = INSTALL.read_text()
        self.assertEqual(src.count(before), 1)
        copy = self.work / "wrong-install.sh"
        copy.write_text(src.replace(before, after))
        return copy

    def refuse(self, script, reason, *args, **params):
        res, calls = self.call(script, *args, **params)
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("yamllint Orb:", res.stderr)
        self.assertIn(reason, res.stderr)
        self.assertFalse(calls, calls)

    def test_failed_pip_status_and_old_selection(self):
        old = self.venv("old")
        module(old / "bin/python", "yamllint", CLI)
        expected = ["pip install yamllint==1.38.0"]
        res, calls = self.call(INSTALL, PHASE4_PIP_EXIT=37)
        self.assertEqual((res.returncode, calls), (37, expected))
        self.assertIn("pip exited 37", res.stderr)
        boundary = '    exit "$status"\n}\n\n# A system copy'
        wrong = self.mutation(boundary, boundary.replace('exit "$status"', "exit 0"))
        masked, calls = self.call(wrong, PHASE4_PIP_EXIT=37)
        self.assertEqual((masked.returncode, calls), (0, expected))
        # Inject only the offline pip fixture into a real freshly created venv.
        creator = self.tools / "python3"
        fixture["shell_program"](creator, 'test "$1 $2 $3" = "-I -m venv"\n'
            + shlex.quote(str(self.python)) + ' -I -m venv --without-pip "$4"\n'
            + 'site=$("$4/bin/python" -I -c "import site; print(site.getsitepackages()[0])")\n'
            + 'mkdir -p "$site"\ncp -R ' + shlex.quote(str(self.pip_package)) + ' "$site/"')
        failed = self.work / "failed"
        res, calls = self.call(INSTALL, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=failed, PHASE4_PIP_EXIT=37)
        self.assertEqual((res.returncode, calls), (37, expected))
        self.assertIn("pip exited 37", res.stderr)
        self.assertTrue((failed / "pyvenv.cfg").is_file())
        # A usable old selection is legitimate only when execute explicitly requests it.
        for entry in (("--show-version",), ()):
            self.refuse(EXECUTE, "could not import yamllint", *entry, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=failed)
            good, calls = self.call(EXECUTE, *entry, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=old)
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertEqual(calls, ["cli --version"] + ([] if entry else ["cli -- input.yml"]))

    def test_partial_venv_and_followup_execute(self):
        # Run the real stdlib builder up to the creation of bin/python and pyvenv.cfg.
        # The test creator then returns the controlled native error.
        creator = self.tools / "python3"
        fixture["shell_program"](creator, 'test "$1 $2 $3" = "-I -m venv"\n'
                                 + shlex.quote(str(self.python)) + ' -I -m venv --without-pip "$4"\nexit 39')
        partial = self.work / "partial"
        res, calls = self.call(INSTALL, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=partial)
        self.assertEqual((res.returncode, calls), (39, []))
        self.assertIn("venv creation exited 39", res.stderr)
        self.assertTrue((partial / "pyvenv.cfg").is_file() and (partial / "bin/python").is_file())
        boundary = '        exit "$status"\n    }\n\n    reason="could not verify bin/python"'
        wrong_status = self.mutation(boundary, boundary.replace('exit "$status"', "exit 0"))
        masked, calls = self.call(wrong_status, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=self.work / "ignored-partial")
        self.assertEqual((masked.returncode, calls), (0, []))
        for entry in (("--show-version",), ()):
            self.refuse(EXECUTE, "could not import yamllint", *entry, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=partial)
        old = self.venv("old")
        module(old / "bin/python", "yamllint", CLI)
        success, calls = self.call(EXECUTE, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=old)
        self.assertEqual((success.returncode, calls), (0, ["cli --version", "cli -- input.yml"]))
        # Reusing the old choice in place of an explicit, unusable one makes this wrong entry succeed.
        wrong = self.work / "stale-execute.sh"
        src = EXECUTE.read_text()
        anchor = 'venv_path="${PARAM_VENV_PATH:-}"'
        self.assertEqual(src.count(anchor), 1)
        wrong.write_text(src.replace(anchor, "venv_path=" + shlex.quote(str(old))))
        stale, calls = self.call(wrong, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=partial)
        self.assertEqual((stale.returncode, calls), (0, ["cli --version", "cli -- input.yml"]))

    def test_pip_environment_before_pip_or_venv(self):
        dest = self.work / "new"
        for name in ("PIP_PYTHON", "PIP_PREFIX", "PIP_ROOT", "PIP_TARGET", "PIP_USER"):
            values = {name: "true" if name == "PIP_USER" else "/unused"}
            self.refuse(INSTALL, name, **values)
            self.refuse(INSTALL, name, PARAM_VENV_PATH=dest, **values)
            self.assertFalse(dest.exists())

    def test_only_selected_base_marker_counts(self):
        other, stdlib = fixture["base_at"](self.work / "other")
        other_marker = stdlib / "EXTERNALLY-MANAGED"
        other_marker.write_text("[externally-managed]\n")
        (self.tools / "python3").symlink_to(other)
        ok, calls = self.call(INSTALL)
        self.assertEqual((ok.returncode, calls), (0, ["pip install yamllint==1.38.0", "cli --version"]))
        self.refuse(INSTALL, "externally managed", PARAM_PYTHON_PATH=other)
        self.assertTrue(other_marker.is_file())

    def test_identity_prefix_and_external_import(self):
        valid = self.venv("valid")
        module(valid / "bin/python", "yamllint", CLI)
        wrapper = self.work / "wrapper"
        fixture["shell_program"](wrapper, 'exec ' + shlex.quote(str(self.python)) + ' "$@"')
        self.refuse(INSTALL, "match python_path", PARAM_PYTHON_PATH=wrapper)
        self.refuse(EXECUTE, "does not match the running Python executable", "--show-version", PARAM_PYTHON_PATH=wrapper)
        self.refuse(INSTALL, "selects a venv", PARAM_PYTHON_PATH=valid / "bin/python")
        self.refuse(EXECUTE, "selects a venv", "--show-version", PARAM_PYTHON_PATH=valid / "bin/python")
        mismatched = self.work / "mismatch"
        (mismatched / "bin").mkdir(parents=True)
        fixture["shell_program"](mismatched / "bin/python", 'exec ' + shlex.quote(str(valid / "bin/python")) + ' "$@"')
        inherited = self.venv("inherited", "--system-site-packages")
        for path, reason in ((self.python.parent.parent, "venv_path selects a base Python (sys.prefix equals sys.base_prefix)"),
                             (mismatched, "sys.prefix does not match venv_path"),
                             (inherited, "yamllint is outside the selected venv")):
            for entry in (("--show-version",), ()):
                self.refuse(EXECUTE, reason, *entry, PARAM_PYTHON_PATH="", PARAM_VENV_PATH=path)
        ok, calls = self.call(EXECUTE, "--show-version", PARAM_PYTHON_PATH="", PARAM_VENV_PATH=valid)
        self.assertEqual((ok.returncode, calls), (0, ["cli --version"]))

    def test_post_install_dependency_and_version(self):
        for env, reason in (({"PHASE4_MISSING_DEP": "1"}, "post-install CLI check failed"),
                            ({"PHASE4_CLI_VERSION": "1.37.1"}, "CLI version does not satisfy")):
            res, calls = self.call(INSTALL, **env)
            self.assertEqual((res.returncode, calls), (2, ["pip install yamllint==1.38.0", "cli --version"]))
            self.assertIn(reason, res.stderr)
        res, calls = self.call(INSTALL)
        self.assertEqual((res.returncode, calls), (0, ["pip install yamllint==1.38.0", "cli --version"]))


if __name__ == "__main__":
    unittest.main()

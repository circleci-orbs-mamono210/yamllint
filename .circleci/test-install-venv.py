#!/usr/bin/env python3
"""L1 calls to the self-contained install step, with real venv and offline pip."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
import tempfile
import unittest
import zipfile


HERE = Path(__file__).resolve().parent
INSTALL = HERE.parent / "src/scripts/install.sh"
BASH = shutil.which("bash")
# Use the same relocatable CPython fixture as the standalone creator's L1.
base_at = runpy.run_path(str(HERE / "test-create-venv.py"))["base_at"]
ORB = "yamllint Orb: install: "
VERSION = "1.38.0"
CLI = '''import json, os, sys
with open(os.environ["R2_TEST_CALLS"], "a", encoding="utf-8") as f:
    f.write("cli " + json.dumps(sys.argv[1:]) + "\\n")
print("yamllint " + os.environ.get("R2_TEST_VERSION", "1.38.0"))
sys.exit(int(os.environ.get("R2_TEST_CLI_EXIT", "0")))
'''


def make_wheel(directory, version=VERSION, cli=CLI):
    """A small, local CLI wheel so success/version tests run real pip without a download."""
    metadata = f"yamllint-{version}.dist-info"
    data = {
        "yamllint/__init__.py": "",
        "yamllint/__main__.py": cli,
        f"{metadata}/METADATA": f"Metadata-Version: 2.1\nName: yamllint\nVersion: {version}\n",
        f"{metadata}/WHEEL": "Wheel-Version: 1.0\nGenerator: orb-l1\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = f"{metadata}/RECORD"
    data[record] = "".join(f"{name},,\n" for name in [*data, record])
    with zipfile.ZipFile(directory / f"yamllint-{version}-py3-none-any.whl", "w") as output:
        for name, value in data.items():
            output.writestr(name, value)


def shell(path, body):
    path.write_text("#!/bin/sh\nset -eu\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)


def facts(python):
    code = '''
import importlib.util, json, pathlib, sys
spec = importlib.util.find_spec("yamllint")
print(json.dumps([sys.prefix, sys.base_prefix, str(pathlib.Path(spec.origin).resolve()) if spec else None]))
'''
    return json.loads(subprocess.check_output([python, "-I", "-c", code], text=True))


class InstallVenv(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory(prefix="orb r2 install ")
        cls.addClassCleanup(root.cleanup)
        cls.root = Path(root.name).resolve()
        cls.base, stdlib = base_at(cls.root / "managed base")
        cls.marker = stdlib / "EXTERNALLY-MANAGED"
        cls.marker.write_text("[externally-managed]\n", encoding="utf-8")
        cls.wheels = cls.root / "wheels"
        cls.wheels.mkdir()
        make_wheel(cls.wheels)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.tools = self.work / "tools"
        self.tools.mkdir()
        self.calls = self.work / "calls"
        self.calls.touch()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("PARAM_", "PIP_", "R2_TEST_")) and k not in {"BASH_ENV", "ENV", "CDPATH"}}
        self.env.update(PATH=str(self.tools) + os.pathsep + self.env["PATH"], PIP_NO_INDEX="1",
                        PIP_FIND_LINKS=self.wheels.as_uri(), PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_CACHE_DIR="1",
                        R2_TEST_CALLS=str(self.calls))
        shell(self.tools / "python", 'echo legacy-python >> "$R2_TEST_CALLS"\nexit 88')
        for name in ("pip", "pip3"):
            shell(self.tools / name, 'echo unexpected-pip >> "$R2_TEST_CALLS"\nexit 87')
        shell(self.tools / "python3", 'echo path-python3 >> "$R2_TEST_CALLS"\nexec '
              + shlex.quote(str(self.base)) + ' "$@"')

    def install(self, case, path="new", version=VERSION, python="", **settings):
        self.calls.write_text("")
        env = dict(self.env, PARAM_VERSION=version, PARAM_PYTHON_PATH=str(python), PARAM_VENV_PATH=str(path))
        env.update(settings)
        result = subprocess.run([BASH, INSTALL], cwd=self.work, env=env, text=True, capture_output=True, timeout=90)
        events = self.calls.read_text().splitlines()
        target = self.work / path
        print(json.dumps({"case": case, "venv_path": str(path), "python_path": str(python), "version": version,
                          "exit": result.returncode, "remaining": str(target) if os.path.lexists(target) else None,
                          "orb_stderr": [line for line in result.stderr.splitlines() if line.startswith(ORB)],
                          "calls": events}))
        return result, events

    def assert_refusal(self, result, reason):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(any(line.startswith(ORB) and reason in line for line in result.stderr.splitlines()), result.stderr)

    def test_public_success_with_path_base_and_explicit_base(self):
        before = facts(self.base)
        marker = hashlib.sha256(self.marker.read_bytes()).hexdigest()
        self.assertEqual(before, [str(self.base.parent.parent), str(self.base.parent.parent), None])
        for name, selected, version in (("PATH only", "", ""), ("explicit with spaces", self.base, "1.38.*")):
            with self.subTest(name=name):
                target = self.work / ("- " + name + " $HOME")
                result, calls = self.install(name, path=target.name, python=selected, version=version)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"yamllint {VERSION}", result.stdout.splitlines())
                self.assertEqual(calls, ([] if selected else ["path-python3"]) + ['cli ["--version"]'])
                prefix, base, origin = facts(target / "bin/python")
                self.assertTrue(target.samefile(prefix))
                self.assertTrue(Path(origin).is_relative_to(target))
                self.assertTrue(self.base.parent.parent.samefile(base))
                self.assertEqual(facts(self.base), before)
                self.assertEqual(hashlib.sha256(self.marker.read_bytes()).hexdigest(), marker)
                print(json.dumps({"case": name, "prefix": prefix, "base_prefix": base, "yamllint_origin": origin,
                                  "base_before_after": before, "marker_sha256": marker}))

    def test_path_venv_installs_only_in_the_new_venv(self):
        first = self.blank_venv("active")
        old = facts(first / "bin/python")
        self.assertIsNone(old[2])
        result, calls = self.install("active venv on PATH", PATH=str(first / "bin") + os.pathsep + self.env["PATH"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['cli ["--version"]'])
        self.assertEqual(facts(first / "bin/python"), old)
        target = self.work / "new"
        prefix, base, origin = facts(target / "bin/python")
        self.assertTrue(target.samefile(prefix))
        self.assertTrue(Path(origin).is_relative_to(target))
        self.assertTrue(self.base.parent.parent.samefile(base))

    def test_destination_environment_refused_before_creation(self):
        for variable, value in (("PIP_TARGET", ""), ("PIP_PREFIX", "elsewhere"), ("PIP_ROOT", "elsewhere"),
                                ("PIP_PYTHON", ""), ("PIP_PYTHON", "/wrong/python"), ("PIP_USER", "TrUe")):
            with self.subTest(variable=variable, value=value):
                result, calls = self.install(f"{variable}={value}", **{variable: value})
                self.assert_refusal(result, variable)
                self.assertIn("no venv created", result.stderr)
                self.assertFalse((self.work / "new").exists())
                self.assertEqual(calls, [])

    def test_existing_entry_and_partial_creation_retry(self):
        target = self.work / "existing"
        target.mkdir()
        kept = target / "data"
        kept.write_bytes(b"original")
        result, calls = self.install("existing directory", path=target)
        self.assert_refusal(result, "already exists")
        self.assertEqual(calls, [])
        self.assertEqual(kept.read_bytes(), b"original")

        shell(self.tools / "python3", 'echo create >> "$R2_TEST_CALLS"\necho partial > "$4/data"\nexit 39')
        result, calls = self.install("partial creation")
        self.assertEqual(result.returncode, 39)
        self.assertIn(str(self.work / "new"), result.stderr)
        self.assertEqual(calls, ["create"])
        result, calls = self.install("retry partial creation")
        self.assert_refusal(result, "already exists")
        self.assertEqual(calls, [])
        self.assertEqual((self.work / "new/data").read_bytes(), b"partial\n")

    def fixture_creator(self, template, delegate):
        # The real creator reserves the destination. Substitute only python3 -m
        # venv's output; the public entry and both prefix tests stay unchanged.
        # The tap sees actual yamllint-installing pip calls even if their target is wrong.
        python = template / "bin/python"
        python.rename(python.with_name("original-python"))
        shell(python, '''if [ "$#" -ge 3 ] && { [ "$1 $2" = "-m pip" ] || [ "$2 $3" = "-m pip" ]; }; then
    printf 'pip %s\\n' "$*" >> "$R2_TEST_CALLS"
    exit "${R2_TEST_PIP_EXIT:-0}"
fi
exec ''' + delegate + ' "$@"')
        shell(self.tools / "python3",
              'test "$#" -eq 4 && test "$1 $2 $3" = "-I -m venv" || exit 91\n'
              'echo create >> "$R2_TEST_CALLS"\ncp -R ' + shlex.quote(str(template) + "/.") + ' "$4/"')

    def blank_venv(self, name="template"):
        path = self.work / name
        subprocess.run([self.base, "-I", "-m", "venv", "--without-pip", path], check=True)
        return path

    def test_postcreation_prefix_failure_never_calls_install_pip(self):
        for name in ("wrong venv", "matching base"):
            with self.subTest(name=name):
                template = self.work / ("fixture-" + name)
                if name == "wrong venv":
                    other = self.blank_venv("other")
                    self.blank_venv(template.name)
                    delegate = shlex.quote(str(other / "bin/python"))
                    diagnostic = "sys.prefix does not match venv_path"
                else:
                    base_at(template)
                    delegate = '"${0%/*}/original-python"'
                    diagnostic = "sys.prefix equals sys.base_prefix"
                self.fixture_creator(template, delegate)
                result, calls = self.install(name, path=name)
                target = self.work / name
                self.assert_refusal(result, diagnostic)
                self.assertIn(f"remaining files at {target}", result.stderr)
                self.assertTrue((target / "bin/python").is_file())
                self.assertEqual(calls, ["create"])

    def test_pip_failure_preserves_native_exit_and_location(self):
        self.fixture_creator(self.blank_venv(), '"${0%/*}/original-python"')
        result, calls = self.install("pip exits 37", R2_TEST_PIP_EXIT="37")
        self.assertEqual(result.returncode, 37)
        self.assertIn("pip exited 37", result.stderr)
        self.assertIn(str(self.work / "new"), result.stderr)
        self.assertEqual(calls, ["create", f"pip -I -m pip install yamllint=={VERSION}"])
        self.assertTrue((self.work / "new/pyvenv.cfg").is_file())
        result, calls = self.install("retry after pip failure")
        self.assert_refusal(result, "already exists")
        self.assertEqual(calls, [])

    def test_missing_or_external_module_cannot_satisfy_install(self):
        for kind in ("missing", "outside symlink", "outside on sys.path"):
            with self.subTest(kind=kind):
                template = self.blank_venv("template " + kind)
                site = Path(subprocess.check_output([template / "bin/python", "-Ic",
                            'import sysconfig; print(sysconfig.get_path("purelib"))'], text=True).strip())
                target = self.work / kind
                if kind != "missing":
                    sibling = self.work / (kind + "-sibling")
                    package = sibling / "yamllint"
                    package.mkdir(parents=True)
                    (package / "__init__.py").touch()
                    (package / "__main__.py").write_text(CLI)
                    if kind == "outside symlink":
                        (site / "yamllint").symlink_to(package)
                    else:
                        (site / "external.pth").write_text(str(sibling) + "\n")
                self.fixture_creator(template, '"${0%/*}/original-python"')
                result, calls = self.install(kind, path=kind)
                self.assert_refusal(result, f"could not verify yamllint inside {target}")
                self.assertEqual(calls, ["create", f"pip -I -m pip install yamllint=={VERSION}"])
                if kind != "missing":
                    self.assertEqual(facts(target / "bin/python")[2], str(package / "__init__.py"))
                    # Positive control: that external CLI by itself does report the requested version.
                    cli = subprocess.check_output([target / "bin/python", "-I", "-m", "yamllint", "--version"],
                                                  env=self.env, text=True)
                    self.assertEqual(cli.strip(), "yamllint " + VERSION)

    def test_installed_cli_must_start_and_match_requirement(self):
        for name, settings, reason in (("CLI failure", {"R2_TEST_CLI_EXIT": "23"}, "CLI check failed"),
                                       ("wrong version", {"R2_TEST_VERSION": "1.37.1"}, "version does not satisfy")):
            with self.subTest(name=name):
                result, calls = self.install(name, path=name, **settings)
                self.assert_refusal(result, reason)
                self.assertEqual(calls, ["path-python3", 'cli ["--version"]'])
                self.assertTrue((self.work / name / "pyvenv.cfg").is_file())


if __name__ == "__main__":
    unittest.main()

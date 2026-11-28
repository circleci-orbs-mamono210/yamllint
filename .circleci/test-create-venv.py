#!/usr/bin/env python3
"""L1 subprocess checks of the R2 product venv builder."""
import concurrent.futures
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
import unittest


BUILDER = Path(__file__).resolve().parents[1] / "src/scripts/create-venv.sh"
BASH = shutil.which("bash")
BASE = Path(sys._base_executable).resolve()
ORB = "yamllint Orb: install: "


def shell_program(path, body):
    path.write_text("#!/bin/sh\nset -eu\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)


def base_at(prefix):
    """A relocatable CPython base with its own stdlib directory and marker location."""
    python = prefix / "bin/python"
    python.parent.mkdir(parents=True)
    shutil.copy2(BASE, python)
    lib = prefix / sys.platlibdir
    lib.mkdir()
    for shared in (Path(sys.base_prefix) / sys.platlibdir).glob("libpython*"):
        (lib / shared.name).symlink_to(shared)
    original = Path(sysconfig.get_path("stdlib"))
    stdlib = lib / original.name
    stdlib.mkdir()
    for entry in original.iterdir():
        if entry.name not in {"__pycache__", "site-packages", "dist-packages", "EXTERNALLY-MANAGED"}:
            (stdlib / entry.name).symlink_to(entry)
    return python, stdlib


def prefixes(python):
    raw = subprocess.check_output([python, "-I", "-c",
                                  "import json,sys; print(json.dumps([sys.prefix,sys.base_prefix]))"], text=True)
    return tuple(map(Path, json.loads(raw)))


class CreateVenv(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="orb r2 ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.tools = self.work / "tools"
        self.tools.mkdir()
        self.calls = self.work / "creation-calls"
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("PARAM_", "PIP_")) and k not in {"BASH_ENV", "ENV", "CDPATH"}}

    def create(self, case, path="new", base="", **settings):
        env = dict(self.env, PARAM_VENV_PATH=str(path), PARAM_PYTHON_PATH=str(base))
        env.update(settings)
        result = subprocess.run([BASH, BUILDER], cwd=self.work, env=env, capture_output=True, text=True, timeout=90)
        entry = self.work / path
        print(json.dumps({"test": self._testMethodName, "case": case, "venv_path": str(path), "python_path": str(base),
                          "pip_env": {k: v for k, v in settings.items() if k.startswith("PIP_")},
                          "exit": result.returncode, "entry_after": str(entry) if os.path.lexists(entry) else None,
                          "diagnostics": result.stderr.splitlines()}))
        return result

    def refused(self, result, reason, *, remaining=None):
        self.assertEqual(result.returncode, 2, result.stderr)
        context = "no venv created" if remaining is None else f"remaining files at {remaining}"
        self.assertTrue(any(line.startswith(ORB) and reason in line and context in line
                            and line.endswith("yamllint was not run") for line in result.stderr.splitlines()),
                        result.stderr)

    def path_with(self, directory):
        return str(directory) + os.pathsep + self.env["PATH"]

    def creator_double(self, body):
        # Faults are injected at the auto-selected python3 -m venv boundary.
        # The child-process entry point and both post-creation checks stay real.
        shell_program(self.tools / "python3",
                      'test "$#" -eq 4 && test "$1 $2 $3" = "-I -m venv" || exit 90\n'
                      'target=$4\nprintf "%s\\n" "$target" >> ' + shlex.quote(str(self.calls)) + "\n" + body)
        return self.path_with(self.tools)

    def assert_standard_venv(self, target):
        self.assertTrue((target / "pyvenv.cfg").is_file())
        python = target / "bin/python"
        actual, base = prefixes(python)
        self.assertTrue(actual.samefile(target))
        self.assertNotEqual(actual, base)
        # Standard venv bootstraps pip. This step stops before installing yamllint.
        output = subprocess.check_output([python, "-I", "-c",
            'import importlib.util,pip; print(pip.__file__); print(importlib.util.find_spec("yamllint"))'], text=True)
        location, package = output.splitlines()
        self.assertTrue(Path(location).resolve().is_relative_to(target.resolve()))
        self.assertEqual(package, "None")

    def test_literal_relative_and_absolute_paths(self):
        (self.work / "~").mkdir()
        for name, path in (("literal", "~/- $HOME $(touch expanded) [*]  "), ("absolute", self.work / "absolute")):
            with self.subTest(name=name):
                result = self.create(name, path, BASE)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(str(BASE), result.stdout)
                self.assert_standard_venv(self.work / path)
        self.assertFalse((self.work / "expanded").exists())

    def test_symlink_parent_and_dotdot_use_the_actual_directory(self):
        nested = self.work / "real/nested"
        nested.mkdir(parents=True)
        (self.work / "link").symlink_to(nested, target_is_directory=True)
        protected = self.work / "env"
        protected.mkdir()
        result = self.create("link then ..", "link/../env/", BASE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_standard_venv(self.work / "real/env")
        self.assertEqual(list(protected.iterdir()), [])

    def test_empty_and_multiline_targets_or_missing_parent(self):
        path = self.creator_double("exit 91")
        for target, reason in (("", "nonempty"), ("a\nb", "LF or CR"), ("a\rb", "LF or CR"),
                               ("missing/child", "existing, accessible parent")):
            with self.subTest(target=target):
                self.refused(self.create("invalid destination", target, PATH=path), reason)
                if target:
                    self.assertFalse(os.path.lexists(self.work / target))
        self.assertFalse((self.work / "missing").exists())
        self.assertFalse(self.calls.exists())

    def test_existing_entries_are_preserved(self):
        path = self.creator_double("exit 91")
        (self.work / "file").write_bytes(b"keep")
        (self.work / "empty").mkdir()
        (self.work / "full").mkdir()
        (self.work / "full/data").write_bytes(b"keep")
        os.mkfifo(self.work / "fifo")
        for link, target in (("file-link", "file"), ("dir-link", "full"), ("dangling", "absent")):
            (self.work / link).symlink_to(target)
        for name in ("empty", "full", "file", "fifo", "file-link", "dir-link", "dangling", "dangling/"):
            entry = self.work / name
            before = entry.lstat()
            with self.subTest(name=name):
                self.refused(self.create(name, name, PATH=path), "already exists")
                after = entry.lstat()
                self.assertEqual((before.st_ino, before.st_mode, before.st_mtime_ns),
                                 (after.st_ino, after.st_mode, after.st_mtime_ns))
        self.assertEqual((self.work / "file").read_bytes(), b"keep")
        self.assertEqual((self.work / "full/data").read_bytes(), b"keep")
        self.assertEqual(list((self.work / "empty").iterdir()), [])
        self.assertFalse((self.work / "absent").exists())
        self.assertFalse(self.calls.exists())

    def test_bad_or_unverifiable_explicit_python(self):
        plain = self.work / "not executable"
        plain.touch()
        for name, body in (("shim", "exec " + shlex.quote(str(BASE)) + ' "$@"'),
                           ("silent", "exit 0"), ("broken", "exit 19")):
            shell_program(self.work / name, body)
        bases = ["python3", str(BASE) + "\n", str(BASE) + "\r", self.work / "missing", plain,
                 self.tools, self.work / "shim", self.work / "silent", self.work / "broken"]
        for base in bases:
            with self.subTest(base=base):
                self.refused(self.create("invalid explicit base", base=base), "python_path")
                self.assertFalse((self.work / "new").exists())

    def test_missing_path_python3_has_no_fallback_to_python(self):
        (self.tools / "python").symlink_to(BASE)
        self.refused(self.create("only python on PATH", PATH=str(self.tools)), "python3 on PATH")
        self.assertFalse((self.work / "new").exists())

    def test_explicit_venv_refused_but_auto_venv_builds_another(self):
        first = self.work / "first"
        subprocess.run([BASE, "-I", "-m", "venv", "--symlinks", "--without-pip", first], check=True)
        python = first / "bin/python3"
        self.assertTrue(python.samefile(BASE))
        original = (first / "pyvenv.cfg").read_bytes()
        self.refused(self.create("explicit existing venv", base=python), "selects a venv")
        self.assertFalse((self.work / "new").exists())
        result = self.create("auto existing venv", PATH=self.path_with(python.parent))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(python), result.stdout)
        self.assert_standard_venv(self.work / "new")
        self.assertEqual((first / "pyvenv.cfg").read_bytes(), original)
        no_pip = subprocess.check_output([python, "-Ic", 'import importlib.util; print(importlib.util.find_spec("pip"))'],
                                         text=True)
        self.assertEqual(no_pip.strip(), "None")

    def test_explicit_link_to_managed_base(self):
        base, stdlib = base_at(self.work / "managed")
        marker = stdlib / "EXTERNALLY-MANAGED"
        marker.write_bytes(b"[externally-managed]\n")
        link = self.work / "selected $HOME"
        link.symlink_to(base)
        seen = subprocess.check_output([link, "-Ic", 'import sysconfig; print(sysconfig.get_path("stdlib"))'], text=True)
        self.assertTrue((Path(seen.strip()) / marker.name).samefile(marker))
        result = self.create("managed base via symlink", base=link)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(base), result.stdout)
        self.assert_standard_venv(self.work / "new")
        self.assertTrue(prefixes(self.work / "new/bin/python")[1].samefile(base.parent.parent))
        self.assertEqual(marker.read_bytes(), b"[externally-managed]\n")

    def test_pip_destination_environment(self):
        path = self.creator_double("exit 37")
        inputs = [(key, value) for key in ("PIP_TARGET", "PIP_PREFIX", "PIP_ROOT", "PIP_PYTHON")
                  for value in ("", "elsewhere")]
        inputs += [("PIP_USER", value) for value in ("1", "Y", "yEs", "T", "TrUe", "ON")]
        for key, value in inputs:
            with self.subTest(key=key, value=value):
                self.refused(self.create(key, PATH=path, **{key: value}), key)
                self.assertFalse((self.work / "new").exists())
        self.assertFalse(self.calls.exists())
        (self.tools / "python3").unlink()
        shell_program(self.tools / "python3", "exec " + shlex.quote(str(BASE)) + ' "$@"')
        result = self.create("auto shim with false PIP_USER", PATH=path, PIP_USER="off")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_standard_venv(self.work / "new")

    def test_partial_failure_preserves_status_files_and_retry(self):
        target = self.work / "new"
        path = self.creator_double('echo partial > "$target/piece"\necho "creation failed here" >&2\nexit 37')
        result = self.create("partial", PATH=path)
        self.assertEqual(result.returncode, 37, result.stderr)
        self.assertIn("creation failed here", result.stderr.splitlines())
        self.assertIn(ORB + f"venv creation exited 37; inspect remaining files at {target}; yamllint was not run",
                      result.stderr.splitlines())
        piece = target / "piece"
        original = piece.stat()
        self.refused(self.create("retry partial", PATH=path), "already exists")
        self.assertEqual(piece.read_bytes(), b"partial\n")
        self.assertEqual(piece.stat().st_ino, original.st_ino)
        self.assertEqual(piece.stat().st_mtime_ns, original.st_mtime_ns)
        self.assertEqual(self.calls.read_text().splitlines(), [str(target)])

    def test_stdlib_creation_failure_keeps_native_exit_and_partial_venv(self):
        base, stdlib = base_at(self.work / "base without ensurepip")
        (stdlib / "ensurepip").unlink()
        control = subprocess.run([base, "-I", "-m", "venv", self.work / "control"],
                                 capture_output=True, text=True)
        self.assertNotEqual(control.returncode, 0)
        target = self.work / "new"
        result = self.create("stdlib venv without ensurepip", base=base)
        self.assertEqual(result.returncode, control.returncode, result.stderr)
        self.assertIn(ORB + f"venv creation exited {control.returncode}; inspect remaining files at {target}; "
                      "yamllint was not run", result.stderr.splitlines())
        self.assertTrue((target / "pyvenv.cfg").is_file())
        self.assertTrue((target / "bin/python").is_file())

    def observed_prefixes(self, target):
        actual, base = prefixes(target / "bin/python")
        print(json.dumps({"test": self._testMethodName, "target": str(target), "sys.prefix": str(actual),
                          "sys.base_prefix": str(base), "same_target": actual.samefile(target), "is_venv": actual != base}))
        return actual, base

    def test_postcheck_rejects_a_different_real_venv(self):
        other = self.work / "other"
        subprocess.run([BASE, "-I", "-m", "venv", "--without-pip", other], check=True)
        wrapper = self.tools / "other-python"
        shell_program(wrapper, "exec " + shlex.quote(str(other / "bin/python")) + ' "$@"')
        path = self.creator_double('mkdir "$target/bin"\ncp ' + shlex.quote(str(wrapper)) + ' "$target/bin/python"')
        target = self.work / "new"
        self.refused(self.create("wrong venv prefix", PATH=path), "sys.prefix does not match venv_path", remaining=target)
        actual, base = self.observed_prefixes(target)
        self.assertTrue(actual.samefile(other))
        self.assertFalse(actual.samefile(target))
        self.assertNotEqual(actual, base)

    def test_postcheck_rejects_a_matching_base_prefix(self):
        template = self.work / "template"
        base_at(template)
        path = self.creator_double("cp -R " + shlex.quote(str(template) + "/.") + ' "$target/"')
        target = self.work / "new"
        self.refused(self.create("matching path but base Python", PATH=path), "sys.prefix equals sys.base_prefix",
                     remaining=target)
        actual, base = self.observed_prefixes(target)
        self.assertTrue(actual.samefile(target))
        self.assertEqual(actual, base)

    def test_postcheck_requires_a_working_python_and_a_probe_result(self):
        for name, body in (("missing", ":"), ("silent", 'mkdir "$target/bin"\nprintf "#!/bin/sh\\nexit 0\\n" '
                                                        '> "$target/bin/python"\nchmod +x "$target/bin/python"')):
            with self.subTest(name=name):
                path = self.creator_double(body)
                target = self.work / name
                self.refused(self.create(name, name, PATH=path), "bin/python", remaining=target)
                self.assertTrue(target.is_dir())

    def test_concurrent_creators_do_not_share_a_destination(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.create, f"concurrent {i}", "shared", BASE) for i in range(2)]
            results = [f.result() for f in futures]
        self.assertEqual(sorted(r.returncode for r in results), [0, 2])
        self.refused(next(r for r in results if r.returncode == 2), "already exists")
        self.assert_standard_venv(self.work / "shared")


if __name__ == "__main__":
    unittest.main()

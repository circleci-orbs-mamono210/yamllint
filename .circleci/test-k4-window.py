#!/usr/bin/env python3
"""Use the consumer's two observation commands around the actual R1 install."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
INSTALL = HERE.parent / "src/scripts/install.sh"
OBSERVER = HERE / "k4-pip-observer.py"
REFUSAL = ("yamllint Orb: install: selected base Python is externally managed (EXTERNALLY-MANAGED); "
           "nothing installed; yamllint was not run\n")
fixture = runpy.run_path(str(HERE / "test-create-venv.py"))
BASH = shutil.which("bash")


class ManagedWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="orb-k4-")
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve()
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith(("PIP_", "PARAM_"))
                   and k not in {"BASH_ENV", "ENV", "VIRTUAL_ENV", "PYTHONPATH"}}
        if os.environ.get("ROUTE_JOB"):
            if (os.environ["ROUTE_JOB"] != "route-e04-r2" or os.environ["ROUTE_IMAGE"] != "ubuntu:24.04"
                    or os.getuid() != 0 or 'VERSION_ID="24.04"' not in Path("/etc/os-release").read_text()):
                raise RuntimeError("K4 requires the managed Ubuntu 24.04 job")
            cls.python = Path("/usr/bin/python3")
        else:
            cls.python, stdlib = fixture["base_at"](cls.root / "managed")
            subprocess.run([cls.python, "-I", "-m", "ensurepip"], env=cls.env, check=True, stdout=subprocess.PIPE)
            (stdlib / "EXTERNALLY-MANAGED").write_text("[externally-managed]\n")
            cls.env["PATH"] = str(cls.python.parent) + os.pathsep + cls.env["PATH"]
        tools = cls.root / "commands"
        tools.mkdir()
        fixture["shell_program"](tools / "yamllint", 'echo called >> "$K4_DECOY"\nexit 97')
        cls.env.update(PATH=str(tools) + os.pathsep + cls.env["PATH"], PARAM_VERSION="1.38.0",
                       PARAM_PYTHON_PATH=str(cls.python), PARAM_VENV_PATH="")
        cls.hook = Path(subprocess.check_output([cls.python, "-I", "-c",
            "import runpy,sys; print(runpy.run_path(sys.argv[1])['hook_path']())", OBSERVER], text=True).strip())

    def setUp(self):
        self.work = self.root / self._testMethodName
        self.work.mkdir()
        self.decoy = self.work / "decoy.log"
        self.env = dict(self.env, K4_DECOY=str(self.decoy))

    def run_process(self, *args):
        return subprocess.run(args, env=self.env, cwd=self.work, text=True, capture_output=True, timeout=60)

    def snapshot(self):
        code = """
import hashlib, importlib.util, json, sys, sysconfig
from pathlib import Path
marker = Path(sysconfig.get_path("stdlib")) / "EXTERNALLY-MANAGED"
print(json.dumps(dict(python=sys.executable, prefix=sys.prefix, base_prefix=sys.base_prefix,
                      marker=str(marker), marker_sha256=hashlib.sha256(marker.read_bytes()).hexdigest(),
                      yamllint_found=importlib.util.find_spec("yamllint") is not None)))
"""
        result = self.run_process(self.python, "-I", "-c", code)
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads(result.stdout)
        self.assertEqual(state["prefix"], state["base_prefix"])
        self.assertFalse(state["yamllint_found"])
        self.assertFalse(self.decoy.exists(), "PATH yamllint ran")
        return state

    def trial(self, case, pip_args=None, damage=None):
        self.window = self.work / case
        script = INSTALL
        if pip_args:
            # Both wrong implementations still emit exactly the genuine refusal.
            boundary = '    inspect_explicit_python "$python_path" R1 >/dev/null'
            source = INSTALL.read_text()
            self.assertEqual(source.count(boundary), 1)
            script = self.work / "install-control.sh"
            command = '"$python_path" -I -m pip ' + pip_args
            if pip_args.startswith("install "):
                # Exercise the ordinary install entry point offline. The real base has to refuse it.
                command = "if " + command + ' >/dev/null 2>pip-refusal.log; then exit 79; fi'
            else:
                command += " >/dev/null"
            script.write_text(source.replace(boundary, "    " + command + "\n" + boundary))
        before = self.snapshot()
        off = self.run_process(BASH, script)
        self.assertEqual((off.returncode, off.stdout, off.stderr), (2, "", REFUSAL))
        self.assertEqual(self.snapshot(), before)
        armed = self.run_process(self.python, "-I", OBSERVER, "begin", self.window)
        self.assertEqual(armed.returncode, 0, armed.stderr)
        paused = self.hook.with_suffix("." + self.root.name + ".paused")
        try:
            if damage == "pause":
                self.hook.rename(paused)
            on = self.run_process(BASH, script)
            if damage == "pause":
                paused.rename(self.hook)
            if damage == "lost":
                (self.window / "events.jsonl").rename(self.work / "lost.jsonl")
            if damage == "opening-control":
                opening = self.window / "begin.json"
                state = json.loads(opening.read_text())
                state["controls"] = []
                opening.write_text(json.dumps(state))
            if damage == "hook-changed":
                # The refusal and its in-window base probe were observed, but continuity was lost.
                current = self.hook.read_bytes()
                self.hook.unlink()
                self.hook.write_bytes(current)
            finished = self.run_process(self.python, "-I", OBSERVER, "end", self.window)
        finally:
            if paused.exists():
                paused.rename(self.hook)
            if self.hook.exists():
                self.run_process(self.python, "-I", OBSERVER, "disarm", self.window).check_returncode()
        after = self.snapshot()
        self.assertEqual(before, after)
        self.assertEqual((on.returncode, on.stdout, on.stderr), (off.returncode, off.stdout, off.stderr))
        if pip_args and pip_args.startswith("install "):
            self.assertIn("externally-managed-environment", (self.work / "pip-refusal.log").read_text())
        report = json.loads((self.window / "result.json").read_text())
        print(json.dumps(dict(case=case, before=before, after=after, decoy_calls=0, exit=on.returncode,
                              stdout=on.stdout, stderr=on.stderr, collector=report)))
        evidence = os.environ.get("ROUTE_SUITE_EVIDENCE")
        if evidence:
            destination = Path(evidence) / "k4" / case
            shutil.copytree(self.window, destination)
            (destination / "install.json").write_text(json.dumps(dict(
                before=before, after=after, decoy_calls=0, exit=on.returncode, stdout=on.stdout, stderr=on.stderr,
                off_exit=off.returncode, off_stdout=off.stdout, off_stderr=off.stderr), indent=2) + "\n")
        self.assertEqual(report["observer_sha256"], hashlib.sha256(OBSERVER.read_bytes()).hexdigest())
        if damage:
            self.assertEqual((finished.returncode, report["status"], report["pip_count"], report["coverage_valid"]),
                             (2, "unconfirmed", None, False))
        else:
            expected = [] if pip_args is None else ["version" if pip_args == "--version" else "install"]
            self.assertEqual([r["operation"] for r in report["observed_pip"]], expected)
            self.assertTrue(report["coverage_valid"])
            self.assertEqual((finished.returncode, report["status"], report["pip_count"]),
                             (1, "pip-started", 1) if expected else (0, "zero", 0))

    def test_managed_refusal(self):
        self.trial("correct")

    def test_version_only_then_refuse(self):
        self.trial("version", "--version")

    def test_pip_install_then_refuse(self):
        self.trial("install", "install --no-index --disable-pip-version-check yamllint==1.38.0")

    def test_stopped_during_install(self):
        self.trial("paused", "--version", damage="pause")
        self.trial("hook-changed", damage="hook-changed")

    def test_missing_evidence(self):
        self.trial("lost", damage="lost")
        self.trial("opening-control", damage="opening-control")


if __name__ == "__main__":
    unittest.main()

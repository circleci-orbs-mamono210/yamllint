#!/usr/bin/env python3
"""Local K4 candidate controls for #5568; use a disposable managed CPython prefix."""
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
fixture = runpy.run_path(str(HERE / "test-install-venv.py"))
REFUSAL = ("yamllint Orb: install: selected base Python is externally managed (EXTERNALLY-MANAGED); "
           "nothing installed; yamllint was not run\n")


class K4Observer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="orb k4 ")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.python, stdlib = fixture["base_at"](self.work / "E04 fixture")
        self.log_dir = self.work / "observation"
        self.log = self.log_dir / "events.jsonl"
        self.decoy = self.work / "decoy-calls"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("PIP_", "PARAM_"))
                    and k not in {"BASH_ENV", "ENV", "CDPATH", "VIRTUAL_ENV"}}
        self.env.update(PATH=os.pathsep.join((str(self.python.parent), self.env["PATH"])), PIP_NO_INDEX="1",
                        PIP_DISABLE_PIP_VERSION_CHECK="1", PARAM_PYTHON_PATH=str(self.python),
                        PARAM_VENV_PATH="", PARAM_VERSION="1.38.0", K4_DECOY=str(self.decoy))
        fixture["shell"](self.python.parent / "yamllint", 'echo called >> "$K4_DECOY"\nexit 97')
        self.run_ok([self.python, "-I", "-m", "ensurepip"])
        self.marker = stdlib / "EXTERNALLY-MANAGED"
        self.marker.write_text("[externally-managed]\n")
        self.fault = self.work / "version-then-refuse.sh"
        source = INSTALL.read_text()
        boundary = '    inspect_explicit_python "$python_path" R1 >/dev/null'
        self.assertEqual(source.count(boundary), 1)
        self.fault.write_text(source.replace(boundary, '    "$python_path" -I -m pip --version >/dev/null\n' + boundary))

    def run_ok(self, argv):
        result = subprocess.run(argv, cwd=self.work, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def snapshot(self):
        yamllint = self.run_ok([self.python, "-I", "-c", "from importlib.util import find_spec; print(find_spec('yamllint'))"])
        return hashlib.sha256(self.marker.read_bytes()).hexdigest(), yamllint.stdout.strip(), self.decoy.exists()

    def events(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()]

    def observe_install(self, script, armed):
        before = self.snapshot()
        offset = len(self.events()) if armed else 0
        result = subprocess.run([shutil.which("bash"), script], cwd=self.work, env=self.env,
                                capture_output=True, text=True, timeout=30)
        window = self.events()[offset:] if armed else []
        after = self.snapshot()
        outcome = (result.returncode, result.stdout, result.stderr, after)
        self.assertEqual(outcome, (2, "", REFUSAL, before))
        self.assertEqual(after[1:], ("None", False))
        expected = [] if script == INSTALL else ["version"]
        if armed:
            starts = {r["pid"] for r in window if r["event"] == "start"}
            self.assertTrue(starts)
            self.assertTrue(all(r["python"] == str(self.python) and r["pid"] in starts for r in window))
            self.assertEqual([r["event"] for r in window].count("command"), 1)  # R1 inspects the base
            self.assertEqual([r["operation"] for r in window if r["event"] == "pip"], expected)
            self.assertFalse(any(r["event"] == "yamllint" for r in window))
        print(json.dumps(dict(variant=script.name, observer=armed, exit=result.returncode,
                              stdout=result.stdout, stderr=result.stderr, before=before, after=after, events=window)))
        return outcome

    def test_observer_off_and_on(self):
        scripts = (INSTALL, self.fault)
        off = [self.observe_install(script, False) for script in scripts]
        self.run_ok([self.python, "-I", OBSERVER, "arm", self.log_dir])
        try:
            self.run_ok([self.python, "-I", "-m", "pip", "--version"])
            self.assertEqual(self.events()[-1]["event"], "pip")
            self.assertEqual(off, [self.observe_install(script, True) for script in scripts])
            offset = len(self.events())
            self.run_ok([self.python, "-I", "-m", "pip", "--version"])
            self.assertEqual([r["operation"] for r in self.events()[offset:] if r["event"] == "pip"], ["version"])
        finally:
            self.run_ok([self.python, "-I", OBSERVER, "disarm", self.log_dir])
        previous = self.log.read_bytes()
        self.run_ok([self.python, "-I", "-m", "pip", "--version"])
        self.assertEqual(self.log.read_bytes(), previous)

    def test_both_install_launch_sites(self):
        self.run_ok([self.python, "-I", OBSERVER, "arm", self.log_dir])
        try:
            for argv, action in ((["python", "-m", "pip", "--version"], "version"),
                                 ([self.python, "-I", "-m", "pip", "install", "--help"], "install")):
                offset = len(self.events())
                self.run_ok(argv)
                self.assertEqual([r["operation"] for r in self.events()[offset:] if r["event"] == "pip"], [action])
        finally:
            self.run_ok([self.python, "-I", OBSERVER, "disarm", self.log_dir])


if __name__ == "__main__":
    unittest.main()

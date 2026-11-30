#!/usr/bin/env python3
"""M-a, M-b and M-d against the two real versions already prepared in each route job."""
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
EXECUTE = (HERE.parent / "src/scripts/execute.sh").read_text()
OBSERVER = HERE / "route-observer.py"
# Use exactly the public command's independent display/body bindings.
routes = runpy.run_path(str(HERE / "test-execute-routes.py"))
BASH = shutil.which("bash")
FILES = {"fixtures/keep.yml", "fixtures/sub/keep.yml"}
CONFIG = "extends: default\nyaml-files: ['*.yml', '*.yaml']\nignore: ['!keep.yml', 'fixtures/']\n"


class RouteFaults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path("/tmp/yamllint-route")
        if os.environ.get("CIRCLECI") != "true":
            root = Path(os.environ.get("PHASE4_ROUTE_ROOT", root)).resolve()
        cls.a, cls.b = root / "A", root / "B"
        for prefix, release in ((cls.a, "1.38.0"), (cls.b, "1.37.1")):
            output = subprocess.check_output([prefix / "bin/python", "-I", "-m", "yamllint", "--version"], text=True)
            if output.strip() != "yamllint " + release:
                raise RuntimeError("Expected real yamllint " + release + " in " + str(prefix))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="orb-route-")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.tools = self.work / "commands"
        self.tools.mkdir()
        self.helper = self.work / "save-env"
        subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", self.helper], check=True)
        self.p = self.helper / "bin/python3"
        self.origins = json.loads(subprocess.check_output([self.p, "-I", "-c",
            'import json,os,select,stat,sys; print(json.dumps({m.__name__:m.__spec__.origin for m in (os,select,stat,sys)}))'],
            text=True))
        decoy = self.tools / "yamllint"
        decoy.write_text('#!/bin/sh\nexport ROUTE_PATH_CLI=1\nexec ' + shlex.quote(str(self.b / "bin/python"))
                         + ' -I -m yamllint "$@"\n')
        decoy.chmod(0o755)
        for target in [*FILES, "fixtures/drop.yml"]:
            path = self.work / target
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("---\nkey: value\n")
        (self.work / "listing.conf").write_text(CONFIG)
        self.trace = self.work / "trace"
        self.trace.mkdir()
        (self.trace / "window").write_text("phase4")
        self.log = self.trace / "launches.jsonl"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("PARAM_", "ROUTE_PATH_CLI"))
                    and k not in {"ENV", "BASH_ENV", "CDPATH", "PYTHONPATH", "YAMLLINT_CONFIG_FILE"}}
        self.env["PATH"] = os.pathsep.join(map(str, [self.tools, self.p.parent]))

    def run_step(self, mode, script, selection, save):
        index = 0 if mode == "display" else 1
        inputs = dict(venv_path=selection, list_files=mode == "listing",
                      config_file="listing.conf" if mode == "listing" else "", output_file="saved.txt" if save else "",
                      targets="fixtures" if mode == "listing" else "fixtures/keep.yml")
        params = routes["bindings"](routes["COMMAND"]["steps"][index]["run"], inputs)
        command = "set -- --show-version\n" + script if mode == "display" else script
        saved = self.work / "saved.txt"
        saved.unlink(missing_ok=True)
        self.log.unlink(missing_ok=True)
        res = subprocess.run([BASH, "-c", command], cwd=self.work, env=dict(self.env, **params),
                             capture_output=True, timeout=45)
        outcome = (res.returncode, res.stdout, res.stderr, saved.read_bytes() if saved.exists() else None)
        rows = [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []
        return outcome, rows

    def compare(self, mode, script=EXECUTE, selection=None, save=False):
        selection = str(self.a) if selection is None else str(selection)
        off, empty = self.run_step(mode, script, selection, save)
        self.assertFalse(empty)
        with ExitStack() as cleanup:
            for python in (self.a / "bin/python", self.b / "bin/python", self.p):
                site = subprocess.check_output([python, "-I", "-c",
                    "import site,sys; print(next(p for p in site.getsitepackages() if p in sys.path))"], text=True).strip()
                with tempfile.NamedTemporaryFile(dir=site, suffix=".pth", prefix="orb_phase4_", mode="w", delete=False) as hook:
                    cleanup.callback(Path(hook.name).unlink)
                    hook.write(f"import runpy; runpy.run_path({str(OBSERVER)!r})['observe']({str(self.trace)!r})\n")
            on, rows = self.run_step(mode, script, selection, save)
        self.assertEqual(off, on, "observer changed exit, stdout, stderr or saved bytes")
        print(json.dumps(dict(test=self._testMethodName, mode=mode, selection=selection, observed_equals_plain=True,
                              exit=on[0], stdout_sha256=hashlib.sha256(on[1]).hexdigest(),
                              stderr=on[2].decode(errors="replace"), rows=rows)))
        return on, rows

    def correct_route(self, rows, mode, prefix, release, via_path=False):
        calls = [r for r in rows if r["action"] == "yamllint"]
        step = "display" if mode == "display" else "body"
        args = ["--version"] if mode == "display" else ["--", "fixtures/keep.yml"]
        if mode == "listing":
            args = ["--config-file", "listing.conf", "--list-files", "--", "fixtures"]
        expected = [["--version"], args] if mode != "display" and not via_path else [args]
        return ([r["args"] for r in calls] == expected and all(
            r["step"] == step and r["executable"] == str(prefix / "bin/python") and r["prefix"] == str(prefix)
            and r["version"] == release and Path(r["origin"]).resolve().is_relative_to(prefix)
            and r["via_path"] == via_path and r["isolated"] == 1 for r in calls))

    def correct_helpers(self, rows):
        helpers = [r for r in rows if r["action"] != "yamllint"]
        return (Counter(r["action"] for r in helpers) == Counter(("prepare", "forward", "finalize"))
                and all(r["executable"] == str(self.p) and r["prefix"] == str(self.helper)
                        and r["isolated"] == 1 and r["origins"] == self.origins for r in helpers))

    def test_display_lint_listing_and_display_only_fault(self):
        binding = 'launcher=("$selected_python" -I -m)'
        self.assertEqual(EXECUTE.count(binding), 1)
        wrong_body = EXECUTE.replace(binding, "launcher=()")
        # A separate wrong-display control plus a version-correct, wrong-body implementation.
        display_line = '    check_environment --show-version'
        self.assertEqual(EXECUTE.count(display_line), 1)
        wrong_display = EXECUTE.replace(display_line, '    yamllint --version')
        for mode in ("display", "lint", "listing"):
            good, rows = self.compare(mode)
            self.assertEqual(good[0], 0, good[2])
            self.assertTrue(self.correct_route(rows, mode, self.a, "1.38.0"))
            bad, rows = self.compare(mode, wrong_display if mode == "display" else wrong_body)
            self.assertEqual(bad[0], 0, bad[2])
            self.assertFalse(self.correct_route(rows, mode, self.a, "1.38.0"))
            self.assertTrue(any(r["via_path"] and r["version"] == "1.37.1" for r in rows))
            if mode == "lint":
                self.assertEqual(good[1], bad[1])  # launch records distinguish equal output
            if mode == "listing":
                self.assertEqual(set(good[1].decode().splitlines()), FILES)
                self.assertEqual(bad[1], b"")
        _, rows = self.compare("display", wrong_body)
        self.assertTrue(self.correct_route(rows, "display", self.a, "1.38.0"))

    def test_missing_selection_and_implicit_path(self):
        missing = self.work / "missing"
        for mode in ("display", "lint"):
            legacy, rows = self.compare(mode, selection="")
            self.assertEqual(legacy[0], 0, legacy[2])
            self.assertTrue(self.correct_route(rows, mode, self.b, "1.37.1", via_path=True))
            refused, rows = self.compare(mode, selection=missing)
            self.assertEqual(refused[:3], (2, b"", b"yamllint Orb: environment: venv_path does not name an accessible directory; yamllint was not run\n"))
            self.assertFalse(rows)
            # Erroneously discarding a missing explicit input silently succeeds on PATH.
            source = EXECUTE.replace('selected_python=""', '[[ -d "$venv_path" ]] || venv_path=""\nselected_python=""', 1)
            fallback, rows = self.compare(mode, source, selection=missing)
            self.assertEqual(fallback[0], 0)
            self.assertTrue(self.correct_route(rows, mode, self.b, "1.37.1", via_path=True))

    def test_wrong_helper_and_isolation(self):
        helper = 'python3 -I -c "${ORB_OUTPUT_HELPER}"'
        self.assertEqual(EXECUTE.count(helper), 3)
        normal, rows = self.compare("listing", save=True)
        self.assertTrue(self.correct_helpers(rows))
        self.assertEqual(normal[3], normal[1])
        self.assertEqual(set(normal[1].decode().splitlines()), FILES)
        wrong, rows = self.compare("listing", EXECUTE.replace(helper, '"$selected_python" -I -c "${ORB_OUTPUT_HELPER}"'), save=True)
        self.assertEqual(wrong, normal)
        self.assertFalse(self.correct_helpers(rows))
        self.assertEqual({r["prefix"] for r in rows if r["action"] != "yamllint"}, {str(self.a)})
        (self.work / "select.py").write_text("raise RuntimeError('cwd select was imported')\n")
        clean, rows = self.compare("listing", save=True)
        self.assertEqual(clean, normal)
        self.assertTrue(self.correct_helpers(rows))
        unisolated, rows = self.compare("listing", EXECUTE.replace(helper, helper.replace(" -I", "")), save=True)
        self.assertFalse(self.correct_helpers(rows))
        built_in = self.origins["select"] in ("built-in", "frozen")
        image = os.environ.get("ROUTE_IMAGE", "")
        if image:
            self.assertEqual(built_in, image.startswith("ubuntu:"))
        if built_in:
            self.assertEqual(unisolated, normal)
            self.assertTrue(all(r["isolated"] == 0 for r in rows if r["action"] != "yamllint"))
        else:
            self.assertNotEqual(unisolated[0], 0)
            self.assertIn(b"cwd select was imported", unisolated[2])
            self.assertIsNone(unisolated[3])

    def test_unavailable_helper_and_disabled_save(self):
        self.env["PATH"] = str(self.tools)
        self.assertIsNone(shutil.which("python3", path=self.env["PATH"]))
        off, rows = self.compare("lint")
        self.assertEqual(off[0], 0, off[2])
        self.assertTrue(self.correct_route(rows, "lint", self.a, "1.38.0"))
        legacy, rows = self.compare("lint", selection="")
        self.assertEqual(legacy[0], 0, legacy[2])
        self.assertTrue(self.correct_route(rows, "lint", self.b, "1.37.1", via_path=True))
        on, rows = self.compare("lint", save=True)
        self.assertEqual(on[0], 2)
        self.assertIn(b"python3 was not found on PATH", on[2])
        self.assertIsNone(on[3])
        self.assertEqual([r["args"] for r in rows], [["--version"]])
        boundary = 'if [[ -z "${OUTPUT_FILE}" ]]; then'
        self.assertEqual(EXECUTE.count(boundary), 1)
        faulty, _ = self.compare("lint", EXECUTE.replace(boundary, 'command -v python3 >/dev/null || exit 91\n' + boundary))
        self.assertEqual(faulty[0], 91)
        # A selected-interpreter fallback would wrongly succeed even though PATH python3 is missing.
        wrong = EXECUTE.replace("if ! command -v python3", 'if ! command -v "$selected_python"')
        wrong = wrong.replace('python3 -I -c "${ORB_OUTPUT_HELPER}"', '"$selected_python" -I -c "${ORB_OUTPUT_HELPER}"')
        fallback, rows = self.compare("listing", wrong, save=True)
        self.assertEqual(fallback[0], 0)
        self.assertFalse(self.correct_helpers(rows))
        self.assertEqual(set(fallback[3].decode().splitlines()), FILES)


if __name__ == "__main__":
    unittest.main()

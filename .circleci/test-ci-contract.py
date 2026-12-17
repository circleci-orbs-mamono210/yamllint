#!/usr/bin/env python3
"""Fault controls for the Phase 5 configuration verifier, using compiler output."""
import copy
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("contract", Path(__file__).with_name("check-ci-contract.py"))
contract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)


class ConfigContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = contract.read_context(os.environ.get("PHASE5_EVIDENCE_DIR", "/tmp/yamllint-phase5"))

    def setUp(self):
        self.c = copy.deepcopy(self.original)

    def rejected(self):
        with self.assertRaises((AssertionError, KeyError)):
            contract.verify(self.c)

    def test_real_compiler_output_passes(self):
        pairs = [f"{v}-py{p}" for v in ("1.37.1", "1.38.0") for p in ("3.13", "3.14")]
        self.assertEqual(contract.verify(self.c), [f"compatibility-{pair}" for pair in pairs]
                         + [f"output-file-{pair}" for pair in pairs])

    def test_packed_script_change(self):
        contract.runs(self.c["packed"]["commands"]["execute"], "Execute yamllint")[0]["command"] += "\ntrue\n"
        self.rejected()

    def test_packed_parameter_mapping_change(self):
        contract.runs(self.c["packed"]["commands"]["execute"], "Execute yamllint")[0]["environment"]["PARAM_LIST_FILES"] = "false"
        self.rejected()

    def test_expanded_script_change(self):
        contract.runs(self.c["expanded"]["jobs"]["command-tests"], "Execute yamllint")[0]["command"] = "true"
        self.rejected()

    def test_expanded_parameter_mapping_change(self):
        contract.runs(self.c["probe_expanded"]["jobs"]["parameter-probe"], "Execute yamllint")[1]["environment"]["PARAM_CONFIG_DATA"] = ""
        self.rejected()

    def test_matrix_case_missing(self):
        del self.c["expanded"]["jobs"]["compatibility-1.37.1-py3.14"]
        self.rejected()

    def test_fixed_install_version_changed(self):
        contract.runs(self.c["expanded"]["jobs"]["compatibility-1.37.1-py3.14"], "Install yamllint")[0]["environment"]["PARAM_VERSION"] = ""
        self.rejected()

    def test_execute_path_defaults_and_types(self):
        for key in contract.EXECUTE_PATHS:
            for change in ({"default": ".venv"}, {"type": "boolean"}):
                with self.subTest(key=key, change=change), patch.dict(self.c["command"]["parameters"][key], change):
                    self.rejected_by("Public execute path defaults or types changed")

    def test_execute_path_source_and_packed_bindings(self):
        for stage, definition in (("Source", self.c["command"]), ("Packed", self.c["packed"]["commands"]["execute"])):
            for name in (contract.DISPLAY, contract.BODY):
                mapping = contract.runs(definition, name)[0]["environment"]
                message = {("Source", contract.DISPLAY): "Source display step or parameter mapping changed",
                           ("Source", contract.BODY): "Source parameter mapping changed",
                           ("Packed", contract.DISPLAY): "Packed display mapping mismatch",
                           ("Packed", contract.BODY): "Packed parameter mapping mismatch"}[stage, name]
                for env in contract.EXECUTE_PATHS.values():
                    with self.subTest(stage=stage, name=name, env=env), patch.dict(mapping):
                        del mapping[env]
                        self.rejected_by(message)

    def test_execute_paths_in_compile_probes(self):
        job = self.c["probe"]["jobs"]["parameter-probe"]
        expanded = self.c["probe_expanded"]["jobs"]["parameter-probe"]
        for i, values in enumerate(contract.PROBES):
            if values and not contract.EXECUTE_PATHS.keys() & values.keys():
                continue
            with self.subTest(values=values):
                steps = job["steps"].copy()
                steps.remove({"yamllint/execute": values})
                with patch.dict(job, steps=steps):
                    self.rejected_by("Parameter probe coverage changed")
            for name, failure in ((contract.DISPLAY, "Expanded display"), (contract.BODY, "Expanded execute")):
                env = contract.runs(expanded, name)[i]["environment"]
                for key in contract.EXECUTE_PATHS.values():
                    with self.subTest(values=values, step=name, key=key), patch.dict(env, {key: "lost binding"}):
                        self.rejected_by(failure + " mapping mismatch")

    def test_execute_display_must_precede_body_and_run(self):
        job = self.c["probe_expanded"]["jobs"]["parameter-probe"]
        display = contract.runs(job, contract.DISPLAY)[0]
        with patch.dict(display, when="always"):
            self.rejected_by("Display and execute must run in order on success")
        steps = job["steps"].copy()
        i = steps.index({"run": display})
        steps[i:i + 2] = steps[i:i + 2][::-1]
        with patch.dict(job, steps=steps):
            self.rejected_by("Display must immediately precede its execute step")

    def test_install_python_source_contract(self):
        self.c["install"]["parameters"]["python_path"]["default"] = "/usr/bin/python3"
        self.rejected_by("Public install parameter contract changed")

    def test_install_python_source_mapping(self):
        contract.runs(self.c["install"], "Install yamllint")[0]["environment"]["PARAM_PYTHON_PATH"] = ""
        self.rejected_by("Source install step or parameter mapping changed")

    def test_install_python_packed_mapping(self):
        packed = self.c["packed"]["commands"]["install"]
        del contract.runs(packed, "Install yamllint")[0]["environment"]["PARAM_PYTHON_PATH"]
        self.rejected_by("Packed parameter mapping mismatch")

    def test_install_probe_default_missing(self):
        job = self.c["probe_expanded"]["jobs"]["parameter-probe"]
        del contract.runs(job, "Install yamllint")[0]["environment"]["PARAM_PYTHON_PATH"]
        self.rejected_by("Expanded install mapping mismatch")

    def test_install_probe_explicit_value_lost(self):
        job = self.c["probe_expanded"]["jobs"]["parameter-probe"]
        for i, values in enumerate(contract.INSTALL_PROBES):
            if values.get("python_path"):
                with self.subTest(values=values):
                    env = contract.runs(job, "Install yamllint")[i]["environment"]
                    with patch.dict(env, PARAM_PYTHON_PATH=""):
                        self.rejected_by("Expanded install mapping mismatch")

    def test_explicit_install_probe_removed(self):
        job = self.c["probe"]["jobs"]["parameter-probe"]
        given = {"version": "1.37.1", "python_path": "/opt/alternate/bin/python3"}
        job["steps"].remove({"yamllint/install": given})
        self.rejected_by("Install parameter probe coverage changed")

    def test_install_venv_source_contract(self):
        self.c["install"]["parameters"]["venv_path"]["default"] = ".venv"
        self.rejected_by("Public install parameter contract changed")

    def test_install_venv_source_mapping(self):
        run = contract.runs(self.c["install"], "Install yamllint")[0]
        run["environment"]["PARAM_VENV_PATH"] = "<< parameters.python_path >>"
        self.rejected_by("Source install step or parameter mapping changed")

    def test_install_venv_packed_mapping(self):
        packed = self.c["packed"]["commands"]["install"]
        del contract.runs(packed, "Install yamllint")[0]["environment"]["PARAM_VENV_PATH"]
        self.rejected_by("Packed parameter mapping mismatch")

    def test_install_venv_probes_cannot_drop_one_input_form(self):
        job = self.c["probe"]["jobs"]["parameter-probe"]
        for given in ({"venv_path": ""}, {"venv_path": "env dir/-$HOME venv"},
                      {"version": "1.38.0", "python_path": "/opt/base python/bin/python3",
                       "venv_path": "/tmp/new venv"}):
            with self.subTest(given=given):
                steps = list(job["steps"])
                steps.remove({"yamllint/install": given})
                with patch.dict(job, steps=steps):
                    self.rejected_by("Install parameter probe coverage changed")

    def test_install_venv_expanded_mapping(self):
        job = self.c["probe_expanded"]["jobs"]["parameter-probe"]
        steps = contract.runs(job, "Install yamllint")
        for i, values in enumerate(contract.INSTALL_PROBES):
            with self.subTest(values=values):
                env = steps[i]["environment"]
                with patch.dict(env):
                    del env["PARAM_VENV_PATH"]
                    self.rejected_by("Expanded install mapping mismatch")
                with patch.dict(env, PARAM_VENV_PATH="wrong venv"):
                    self.rejected_by("Expanded install mapping mismatch")

    def test_fixed_executor_changed(self):
        self.c["expanded"]["jobs"]["compatibility-1.37.1-py3.14"]["docker"][0]["image"] = "cimg/python:3.13"
        self.rejected()

    def test_pack_dependency_missing(self):
        jobs = contract.workflow_jobs(self.c["expanded"], "test-deploy")
        jobs["orb-tools/pack"]["requires"].remove("compatibility-1.37.1-py3.14")
        self.rejected()

    def test_failed_upstream_allowed(self):
        jobs = contract.workflow_jobs(self.c["expanded"], "test-deploy")
        jobs["orb-tools/pack"]["upstream"]["command-tests"] = ["success", "failed"]
        self.rejected()

    def test_legacy_and_fixed_axes_cannot_shrink_with_the_manifest(self):
        with patch.dict(self.c["manifest"]["legacy_job_sha256"]):
            del self.c["manifest"]["legacy_job_sha256"]["command-tests"]
            self.rejected_by("Legacy integration job set changed")
        with patch.dict(self.c["manifest"], versions=["1.38.0"]):
            self.rejected_by("Fixed matrix axes changed")

    def test_compiled_upstream_must_record_success(self):
        pack = contract.workflow_jobs(self.c["expanded"], "test-deploy")["orb-tools/pack"]
        del pack["upstream"]
        self.rejected_by("Non-success upstream gate")

    def test_route_job_missing_or_extra(self):
        jobs = self.c["expanded"]["workflows"]["test-deploy"]["jobs"]
        entry = next(item for item in jobs if "route-e01-r2" in item)
        jobs.remove(entry)
        self.rejected()
        jobs.append(entry)
        jobs.append({"unplanned-route": copy.deepcopy(entry["route-e01-r2"])})
        self.rejected_by("Unexpected release workflow jobs")

    def test_route_success_dependency_required(self):
        pack = contract.workflow_jobs(self.c["expanded"], "test-deploy")["orb-tools/pack"]
        for name in contract.ROUTE_JOBS:
            with self.subTest(name=name), patch.dict(pack, requires=[x for x in pack["requires"] if x != name]):
                self.rejected_by("Required job missing")
            with self.subTest(name=name), patch.dict(pack["upstream"], {name: ["success", "failed"]}):
                self.rejected_by("Non-success upstream gate")

    def test_source_pack_requires_each_route(self):
        # Mutate the exact injected input as well, to reach the source gate.
        for kind in ("source", "injected"):
            pack = contract.workflow_jobs(self.c[kind], "test-deploy")["orb-tools/pack"]
            pack["requires"].remove("route-e03-r1")
        self.rejected_by("Required job missing")

    def test_route_suite_assignment_cannot_drop_or_shorten_a_suite(self):
        for job, suites in self.c["manifest"]["route_suites"].items():
            for suite, count in list(suites.items()):
                with self.subTest(job=job, suite=suite), patch.dict(suites):
                    del suites[suite]
                    self.rejected_by("Additional job suite assignment or count changed")
                with self.subTest(job=job, suite=suite), patch.dict(suites, {suite: count - 1}):
                    self.rejected_by("Additional job suite assignment or count changed")

    def test_route_actual_count_and_failures(self):
        runner = contract.load_script("run-route-suites")
        log = "Ran 5 tests in 1.0s\n\nOK\n"
        self.assertEqual(runner.completed(log, 0, 5), (5, True))
        for text, code, count in ((log, 0, 6), (log, 1, 5), (log + log, 0, 5),
                                  (log.replace("OK", "OK (skipped=1)"), 0, 5), ("OK", 0, 5)):
            self.assertFalse(runner.completed(text, code, count)[1])

    def test_extra_phase4_suite_or_assignment_is_rejected(self):
        jobs = self.c["manifest"]["route_suites"]
        for job, suite in (("route-e02-r2", "test-k4-window.py"), ("route-e04-r2", "unexpected.py")):
            with self.subTest(job=job, suite=suite), patch.dict(jobs[job], {suite: 1}):
                self.rejected_by("Additional job suite assignment or count changed")

    def test_save_helper_flags_in_packed_and_compiled_commands(self):
        definitions = [self.c["packed"]["commands"]["execute"]]
        definitions += [self.c["expanded"]["jobs"][name] for name in contract.ROUTE_JOBS]
        for definition in definitions:
            script = contract.runs(definition, contract.BODY)[0]["command"]
            contract.verify_save_launches(script)
            for phase in ("prepare", "forward", "finalize"):
                invocation = 'python3 -I -c "${ORB_OUTPUT_HELPER}" ' + phase
                for wrong in (invocation.replace(" -I", ""), invocation.replace("python3", '"$selected_python"')):
                    with self.subTest(phase=phase, wrong=wrong), self.assertRaisesRegex(AssertionError, "Save helpers"):
                        contract.verify_save_launches(script.replace(invocation, wrong))

    def test_route_runtime_and_evidence_must_run(self):
        job = self.c["expanded"]["jobs"]["route-e04-r2"]
        for step in job["steps"]:
            if isinstance(step, dict) and step.get("run", {}).get("name") == "Run the assigned L1 and L4 suites":
                with patch.dict(step["run"], command="true"):
                    self.rejected_by("Additional user step, suite runner or artifact changed")
        with patch.dict(job, steps=job["steps"][:-1]):
            self.rejected_by("Additional job step count changed")
        with patch.dict(job, docker=[{"image": "ubuntu:22.04"}]):
            self.rejected_by("Additional image or resource class changed")
        with patch.dict(contract.runs(job, contract.BODY)[0], background=True):
            self.rejected()

    def test_route_observers_and_runner_must_be_pinned(self):
        pins = self.c["manifest"]["feature_suite_sha256"]
        for name in ("route-evidence.py", "route-observer.py", "k4-pip-observer.py", "run-route-suites.py",
                     *contract.ROUTE_ONLY_SUITES):
            with self.subTest(name=name), patch.dict(pins):
                del pins[name]
                self.rejected_by("Feature-owned verification is not pinned")

    def test_workflow_conditions_and_additional_workflows_are_rejected(self):
        for key, name in (("setup", "lint-pack"), ("setup_expanded", "lint-pack"),
                          ("source", "test-deploy"), ("expanded", "test-deploy")):
            config = self.c[key]
            workflows = config["workflows"]
            with self.subTest(key=key, change="condition"), patch.dict(workflows[name], when=False):
                with self.assertRaisesRegex(AssertionError, "unconditional"):
                    contract.workflow_jobs(config, name)
            with self.subTest(key=key, change="extra"), patch.dict(workflows, extra=workflows[name]):
                with self.assertRaisesRegex(AssertionError, "unconditional"):
                    contract.workflow_jobs(config, name)

    def test_setup_callers_cannot_be_hidden_by_display_names(self):
        for key in ("setup", "setup_expanded"):
            entries = self.c[key]["workflows"]["lint-pack"]["jobs"]
            for entry in entries:
                caller, options = next(iter(entry.items()))
                with self.subTest(key=key, caller=caller), patch.dict(entry, clear=True):
                    entry["other/job"] = dict(options, name=options.get("name", caller))
                    with self.assertRaisesRegex(AssertionError, "Unexpected caller"):
                        contract.verify_setup(self.c["setup"], self.c["setup_expanded"])

    def test_setup_name_and_job_count(self):
        for key in ("setup", "setup_expanded"):
            workflow = self.c[key]["workflows"]["lint-pack"]
            entries = workflow["jobs"]
            lint = contract.workflow_jobs(self.c[key], "lint-pack")["orb-lint"]
            for name in ("different", "orb-tools/lint"):
                with self.subTest(key=key, name=name), patch.dict(lint, name=name):
                    with self.assertRaises(AssertionError):
                        contract.verify_setup(self.c["setup"], self.c["setup_expanded"])
            for changed in ([e for e in entries if lint not in e.values()], entries + [entries[0]]):
                with self.subTest(key=key, size=len(changed)), patch.dict(workflow, jobs=changed):
                    with self.assertRaises(AssertionError):
                        contract.verify_setup(self.c["setup"], self.c["setup_expanded"])

    def test_setup_dependencies_context_and_tag_filters(self):
        for key in ("setup", "setup_expanded"):
            jobs = contract.workflow_jobs(self.c[key], "lint-pack")
            for name, job in jobs.items():
                wrong_tags = {"only": "/.*/"} if name == "orb-lint" else {"ignore": "/.*/"}
                changes = [
                    {"context": "CIRCLECI_ORBS"}, {"filters": {"tags": wrong_tags}},
                    {"requires": job.get("requires", []) + ["orb-tools/pack" if name == "orb-lint" else "orb-lint"]},
                    {"upstream": {"orb-lint": ["success"]}},
                ]
                for change in changes:
                    with self.subTest(key=key, name=name, change=change), patch.dict(job, change):
                        with self.assertRaises(AssertionError):
                            contract.verify_setup(self.c["setup"], self.c["setup_expanded"])

    def test_orb_lint_must_use_the_published_job_without_overrides(self):
        source, expanded = self.c["setup"], self.c["setup_expanded"]
        lint = contract.workflow_jobs(source, "lint-pack")["orb-lint"]
        with patch.dict(source["orbs"], {"orb-lint": "orbss/orb-lint@0.3"}):
            with self.assertRaisesRegex(AssertionError, "Unexpected orb-lint import"):
                contract.verify_setup(source, expanded)
        for override in ({"checker_ref": "main"}, {"checker_ref": "v0.3.0"}, {"post-steps": [{"run": "true"}]},
                         {"pre-steps": [{"run": "true"}]}, {"filters": {"branches": {"only": "main"}}}):
            with self.subTest(override=override), patch.dict(lint, override):
                with self.assertRaisesRegex(AssertionError, "Unexpected orb-lint invocation"):
                    contract.verify_setup(source, expanded)
        job = expanded["jobs"]["orb-lint"]
        changes = [{"parallelism": 3}, {"shell": "/bin/true"},
                   {"steps": job["steps"] + [{"run": {"command": "true"}}]},
                   {"steps": job["steps"][:-1]}, {"environment": {"ORB_LINT_EXPECTED_EXIT_CODE": "1"}}]
        for change in changes:
            with self.subTest(field=next(iter(change))), patch.dict(job, change):
                with self.assertRaisesRegex(AssertionError, "Expanded orb-lint"):
                    contract.verify_setup(source, expanded)

    def test_publish_caller_and_boundary_in_source_and_expansion(self):
        for key in ("source", "expanded"):
            config = self.c[key]
            jobs = contract.workflow_jobs(config, "test-deploy")
            required = jobs["orb-tools/pack"]["requires"]
            expanded = key == "expanded"
            contract.verify_release(config, required, expanded=expanded)
            for entry in config["workflows"]["test-deploy"]["jobs"]:
                name, opts = next(iter(entry.items()))
                if name in ("orb-tools/pack", "orb-tools/publish"):
                    with self.subTest(key=key, name=name), patch.dict(entry, clear=True):
                        entry["other/job"] = dict(opts, name=name)
                        with self.assertRaisesRegex(AssertionError, "Unexpected caller"):
                            contract.verify_release(config, required, expanded=expanded)
            publish = jobs["orb-tools/publish"]
            for change in ({"requires": ["orb-tools/pack", "orb-lint"]}, {"context": "other"},
                           {"filters": {"tags": {"only": contract.TAG_FILTER}}},
                           {"filters": {"branches": {"ignore": "/.*/"}, "tags": {"only": "/.*/"}}}):
                with self.subTest(key=key, change=change), patch.dict(publish, change):
                    with self.assertRaises(AssertionError):
                        contract.verify_release(config, required, expanded=expanded)

    def test_contract_scripts_must_both_have_current_pins(self):
        pins = self.c["manifest"]["feature_suite_sha256"]
        previous = {
            "check-ci-contract.py": "23b4f3936c69aa54406000a7ebc9508411d0ff6888114aeb514518ab42e1030e",
            "test-ci-contract.py": "a38ca42cfef42e3e20e4518197928cb488e503ed33ec3ac261244d35944f0e6d",
        }
        for name, old_hash in previous.items():
            with self.subTest(name=name), patch.dict(pins, {name: old_hash}):
                with self.assertRaisesRegex(AssertionError, "changed without updating its evidence: " + name):
                    contract.verify_pins(self.c["manifest"])

    def test_publish_dependency_missing(self):
        contract.workflow_jobs(self.c["expanded"], "test-deploy")["orb-tools/publish"]["requires"] = []
        self.rejected()

    def test_context_on_test_job(self):
        contract.workflow_jobs(self.c["expanded"], "test-deploy")["command-tests"]["context"] = "CIRCLECI_ORBS"
        self.rejected()

    def test_publish_filter_widened(self):
        contract.workflow_jobs(self.c["expanded"], "test-deploy")["orb-tools/publish"]["filters"]["tags"]["only"] = "/.*/"
        self.rejected()

    def test_unverified_continuation_file(self):
        job = self.c["setup_expanded"]["jobs"]["orb-tools/continue"]
        contract.runs(job, "Continuing To Orb Testing And Deployment")[0]["environment"]["ORB_VAL_CONTINUE_CONFIG_PATH"] = ".circleci/test-deploy.yml"
        self.rejected()

    def test_legacy_shim_change(self):
        job = self.c["source"]["jobs"]["targets-test"]
        contract.runs(job, "Prepare target selection verifier")[0]["command"] += "\ntrue\n"
        self.rejected()

    def test_runtime_metadata_missing(self):
        job = self.c["expanded"]["jobs"]["command-tests"]
        job["steps"].remove({"run": contract.runs(job, "Record resolved runtime for this integration job")[0]})
        self.rejected()

    def runtime_job(self):
        return self.c["expanded"]["jobs"]["compatibility-1.37.1-py3.14"]

    def test_runtime_observer_missing(self):
        job = self.runtime_job()
        job["steps"].remove({"run": contract.runs(job, "Verify all body calls and results")[0]})
        self.rejected()

    def test_runtime_observer_duplicated(self):
        job = self.runtime_job()
        job["steps"].append({"run": contract.runs(job, "Verify all body calls and results")[0]})
        self.rejected()

    def test_runtime_step_can_be_skipped(self):
        contract.runs(self.runtime_job(), "Verify all body calls and results")[0]["when"] = "on_fail"
        self.rejected()

    def test_runtime_step_backgrounded(self):
        contract.runs(self.runtime_job(), "Verify all body calls and results")[0]["background"] = True
        self.rejected()

    def test_runtime_parameter_rewritten(self):
        contract.runs(self.runtime_job(), "Execute yamllint")[4]["environment"]["PARAM_NO_WARNINGS"] = "true"
        self.rejected()

    def test_observer_environment_normalization(self):
        contract.runs(self.runtime_job(), "Expect hidden-warning")[0]["environment"] = {"PARAM_NO_WARNINGS": "true"}
        self.rejected()

    def test_runtime_identity_scope_changed(self):
        environment = self.runtime_job()["environment"]
        if isinstance(environment, list):
            environment = next(item for item in environment if "VERIFICATION_SCOPE" in item)
        environment["VERIFICATION_SCOPE"] = "consumer"
        self.rejected()

    def test_runtime_identity_duplicate(self):
        self.runtime_job()["environment"] = [
            {"VERIFICATION_SCOPE": "source"}, {"VERIFICATION_SCOPE": "consumer"}]
        self.rejected()

    def test_source_runtime_case_removed(self):
        job = self.c["source"]["jobs"]["compatibility-tests"]
        job["steps"].remove({"run": contract.runs(job, "Expect hidden-warning")[0]})
        self.rejected()

    def test_runtime_order_changed(self):
        job = self.runtime_job()
        step = {"run": contract.runs(job, "Verify all body calls and results")[0]}
        job["steps"].remove(step)
        job["steps"].insert(1, step)
        self.rejected()

    # output_file (#5508): each check of the new parameter set and mapping
    # must reject its own fault, identified by the check's message.
    def rejected_by(self, message):
        with self.assertRaisesRegex(AssertionError, message):
            contract.verify(self.c)

    def test_output_file_removed_from_source_api(self):
        del self.c["command"]["parameters"]["output_file"]
        self.rejected_by("Public parameter set changed")

    def test_verifier_parameter_set_without_output_file(self):
        parameters = {k: v for k, v in contract.PARAMETERS.items() if k != "output_file"}
        with patch.object(contract, "PARAMETERS", parameters):
            self.rejected_by("Public parameter set changed")

    def test_output_file_source_mapping_changed(self):
        execute = contract.runs(self.c["command"], "Execute yamllint")[0]
        execute["environment"]["PARAM_OUTPUT_FILE"] = "<< parameters.format >>"
        self.rejected_by("Source parameter mapping changed")

    def test_packed_output_file_default_changed(self):
        self.c["packed"]["commands"]["execute"]["parameters"]["output_file"]["default"] = "lint.txt"
        self.rejected_by("Packed API differs from source")

    def test_packed_output_file_mapping_changed(self):
        execute = contract.runs(self.c["packed"]["commands"]["execute"], "Execute yamllint")[0]
        execute["environment"]["PARAM_OUTPUT_FILE"] = "<< parameters.targets >>"
        self.rejected_by("Packed parameter mapping mismatch")

    def test_expanded_output_file_value_changed(self):
        execute = contract.runs(self.c["expanded"]["jobs"]["command-tests"], "Execute yamllint")[0]
        execute["environment"]["PARAM_OUTPUT_FILE"] = "lint.txt"
        self.rejected_by("Expanded execute mapping mismatch")

    def test_expanded_output_file_mapping_missing(self):
        del contract.runs(self.runtime_job(), "Execute yamllint")[0]["environment"]["PARAM_OUTPUT_FILE"]
        self.rejected_by("Expanded execute mapping mismatch")

    # #5510: output_file matrix, its step observer, pack gate, probes, suites and pins.
    OUTPUT_TEMPLATE = "output-file-<< matrix.yamllint-version >>-py<< matrix.python-version >>"

    def output_job(self):
        return self.c["expanded"]["jobs"]["output-file-1.37.1-py3.14"]

    def source_change(self, change):
        """Change the source and the continued config alike, so later checks are reached."""
        for key in ("source", "injected"):
            change(self.c[key])

    def test_output_matrix_case_missing(self):
        del self.c["expanded"]["jobs"]["output-file-1.38.0-py3.13"]
        self.rejected()

    def test_output_matrix_narrowed(self):
        self.source_change(lambda config: contract.workflow_jobs(config, "test-deploy")[self.OUTPUT_TEMPLATE]
                           ["matrix"]["parameters"].update({"python-version": ["3.14"]}))
        self.rejected_by("Fixed matrix changed")

    def test_output_pack_dependency_missing(self):
        jobs = contract.workflow_jobs(self.c["expanded"], "test-deploy")
        jobs["orb-tools/pack"]["requires"].remove("output-file-1.37.1-py3.14")
        self.rejected_by("Required job missing or unexpected dependency")

    def test_output_alias_not_required_by_pack(self):
        self.source_change(lambda config: contract.workflow_jobs(config, "test-deploy")["orb-tools/pack"]
                           ["requires"].remove("output-file-matrix"))
        self.rejected_by("Required job missing or unexpected dependency")

    def test_output_job_image_changed(self):
        self.output_job()["docker"][0]["image"] = "cimg/python:3.13"
        self.rejected_by("Fixed image mismatch")

    def test_output_job_install_version_changed(self):
        contract.runs(self.output_job(), "Install yamllint")[0]["environment"]["PARAM_VERSION"] = "1.38.0"
        self.rejected_by("Expanded install mapping mismatch")

    def test_output_value_rewritten(self):
        contract.runs(self.output_job(), "Execute yamllint")[9]["environment"]["PARAM_OUTPUT_FILE"] = "lint.txt"
        self.rejected_by("Expanded execute mapping mismatch")

    def test_output_omitted_case_gets_a_value(self):
        contract.runs(self.output_job(), "Execute yamllint")[0]["environment"]["PARAM_OUTPUT_FILE"] = "lint.txt"
        self.rejected_by("Expanded execute mapping mismatch")

    def test_output_observer_missing(self):
        job = self.output_job()
        job["steps"].remove({"run": contract.runs(job, "Verify output_file observations")[0]})
        self.rejected_by("Runtime observation step missing or duplicated")

    def test_output_observer_skipped(self):
        contract.runs(self.output_job(), "Verify output_file observations")[0]["when"] = "always"
        self.rejected_by("Runtime checks must complete successfully before packing")

    def test_output_observer_backgrounded(self):
        contract.runs(self.output_job(), "Observe hidden-warning")[0]["background"] = True
        self.rejected_by("Runtime checks must complete successfully before packing")

    def test_output_observer_environment(self):
        contract.runs(self.output_job(), "Observe saving-empty")[0]["environment"] = {"PARAM_OUTPUT_FILE": "x"}
        self.rejected_by("Observer must not normalize parameter values")

    def test_output_runtime_identity_changed(self):
        environment = self.output_job()["environment"]
        if isinstance(environment, list):
            environment = next(item for item in environment if "EXPECTED_YAMLLINT" in item)
        environment["EXPECTED_YAMLLINT"] = "1.38.0"
        self.rejected_by("Runtime identity environment changed")

    def test_output_source_case_changed(self):
        def change(config):
            step = next(s for s in config["jobs"]["output-file-tests"]["steps"]
                        if isinstance(s, dict) and s.get("run", {}).get("name") == "Observe config-file")
            step["run"]["command"] += " --local"
        self.source_change(change)
        self.rejected_by("Required runtime cases, typed parameters or observer steps changed")

    def test_output_observer_structure_without_pin_protection(self):
        # Even with the pin moved to the changed job, a job without the final check is rejected.
        def change(config):
            steps = config["jobs"]["output-file-tests"]["steps"]
            steps.remove(next(s for s in steps if isinstance(s, dict)
                              and s.get("run", {}).get("name") == "Verify output_file observations"))
        self.source_change(change)
        self.c["manifest"]["output_runtime_job_sha256"] = contract.digest(self.c["source"]["jobs"]["output-file-tests"])
        self.rejected_by("output_file step observer bypassed")

    def test_output_job_pin_changed(self):
        self.c["manifest"]["output_runtime_job_sha256"] = "0" * 64
        self.rejected_by("Required runtime cases, typed parameters or observer steps changed")

    def test_probe_output_file_value_changed(self):
        probe = self.c["probe_expanded"]["jobs"]["parameter-probe"]
        contract.runs(probe, "Execute yamllint")[4]["environment"]["PARAM_OUTPUT_FILE"] = "results dir/lint.txt"
        self.rejected_by("Expanded execute mapping mismatch")

    def test_probes_without_non_default_output_file(self):
        with patch.object(contract, "PROBES", contract.PROBES[:4]):
            self.rejected_by("Parameter probe coverage changed")

    def test_matrix_suite_removed(self):
        self.c["suites"].remove(("test-output-runtime.py", 23))
        self.rejected_by("Fixed-matrix behavior suites changed")

    def test_matrix_suite_count_changed(self):
        index = self.c["suites"].index(("test-output-file.py", 20))
        self.c["suites"][index] = ("test-output-file.py", 19)
        self.rejected_by("Fixed-matrix behavior suites changed")

    def test_feature_pin_changed(self):
        self.c["manifest"]["feature_suite_sha256"]["verify-output-file.py"] = "0" * 64
        self.rejected_by("Feature-owned verification changed without updating its evidence: verify-output-file.py")

    def test_feature_pin_removed(self):
        del self.c["manifest"]["feature_suite_sha256"]["test-output-phase1.py"]
        self.rejected_by("Feature-owned verification is not pinned: test-output-phase1.py")

    # #5512: published-consumer template, compiled with the packed Orb inline.
    D08 = "d08-failed-lint-artifact"

    def consumer_change(self, change):
        """Change the generated configuration and its compiled input alike."""
        for key in ("consumer", "consumer_inline"):
            change(self.c[key])

    consumer_rejected = rejected_by

    def d08_run(self, name):
        return contract.runs(self.c["consumer_expanded"]["jobs"][self.D08], name)

    def test_consumer_configuration_edited_after_generation(self):
        self.c["consumer_text"] += "# edited\n"
        self.rejected_by("Consumer configuration is not the template")

    def test_consumer_orb_reference_changed(self):
        self.consumer_change(lambda config: config["orbs"].update(extra="circleci/orb-tools@12.5.0"))
        self.consumer_rejected("reference only the published")

    def test_consumer_context_added(self):
        self.consumer_change(lambda config: config["workflows"]["consumer-acceptance"]["jobs"].append(
            {"minimal": {"name": "again", "context": "CIRCLECI_ORBS"}}))
        self.consumer_rejected("Forbidden mechanism")

    def test_consumer_d08_in_required_workflow(self):
        self.consumer_change(lambda config: config["workflows"]["consumer-acceptance"]["jobs"].append(self.D08))
        self.consumer_rejected("Consumer workflows changed")

    def test_consumer_compiled_input_differs(self):
        self.c["consumer_inline"]["jobs"]["minimal"]["steps"].append("yamllint/execute")
        self.rejected_by("Compiled consumer input is not the template plus the packed Orb")

    def test_consumer_compiled_with_another_orb(self):
        self.c["consumer_inline"]["orbs"]["yamllint"] = {"commands": {}}
        self.rejected_by("Compiled consumer input is not the template plus the packed Orb")

    def test_consumer_expanded_job_missing(self):
        del self.c["consumer_expanded"]["jobs"]["output-file-acceptance-1.37.1"]
        self.rejected_by("Expanded consumer job set changed")

    def test_consumer_expanded_image_changed(self):
        self.c["consumer_expanded"]["jobs"]["boolean-acceptance-1.38.0"]["docker"][0]["image"] = "cimg/python:3.13"
        self.rejected_by("consumer image changed")

    def test_consumer_expanded_version_changed(self):
        job = self.c["consumer_expanded"]["jobs"]["output-file-acceptance-1.37.1"]
        contract.runs(job, "Install yamllint")[0]["environment"]["PARAM_VERSION"] = "1.38.0"
        self.rejected_by("expanded install environment changed")

    def test_consumer_install_python_default_missing(self):
        job = self.c["consumer_expanded"]["jobs"]["minimal"]
        del contract.runs(job, "Install yamllint")[0]["environment"]["PARAM_PYTHON_PATH"]
        self.rejected_by("expanded install environment changed")

    def test_consumer_install_python_default_overridden(self):
        job = self.c["consumer_expanded"]["jobs"]["output-file-acceptance-1.37.1"]
        contract.runs(job, "Install yamllint")[0]["environment"]["PARAM_PYTHON_PATH"] = "/usr/bin/python3"
        self.rejected_by("expanded install environment changed")

    def test_consumer_install_venv_default_missing(self):
        job = self.c["consumer_expanded"]["jobs"]["minimal"]
        del contract.runs(job, "Install yamllint")[0]["environment"]["PARAM_VENV_PATH"]
        self.rejected_by("expanded install environment changed")

    def test_consumer_install_venv_default_overridden(self):
        job = self.c["consumer_expanded"]["jobs"]["output-file-acceptance-1.37.1"]
        contract.runs(job, "Install yamllint")[0]["environment"]["PARAM_VENV_PATH"] = ".venv"
        self.rejected_by("expanded install environment changed")

    def test_consumer_expanded_output_value_rewritten(self):
        job = self.c["consumer_expanded"]["jobs"]["output-file-acceptance-1.38.0"]
        contract.runs(job, "Execute yamllint")[2]["environment"]["PARAM_OUTPUT_FILE"] = "lint.txt"
        self.rejected_by("typed parameters were not delivered unchanged")

    def test_d08_body_step_not_unique(self):
        job = self.c["consumer_expanded"]["jobs"][self.D08]
        job["steps"].append({"run": copy.deepcopy(self.d08_run("Execute yamllint")[0])})
        self.rejected_by('unexpected number of "Execute yamllint" steps')

    def test_d08_body_step_replaced(self):
        self.d08_run("Execute yamllint")[0]["command"] = "yamllint . || true"
        self.rejected_by("body step is not the Orb script")

    def test_d08_parameters_changed(self):
        self.d08_run("Execute yamllint")[0]["environment"]["PARAM_FORMAT"] = "standard"
        self.rejected_by("typed parameters were not delivered unchanged")

    def test_d08_body_can_be_skipped(self):
        self.d08_run("Execute yamllint")[0]["when"] = "on_fail"
        self.rejected_by("body step condition changed")

    def test_d08_step_between_version_and_body(self):
        job = self.c["consumer_expanded"]["jobs"][self.D08]
        index = job["steps"].index({"run": self.d08_run("Execute yamllint")[0]})
        job["steps"].insert(index, {"run": {"name": "Wrap yamllint", "command": "true"}})
        self.rejected_by('must be unique and directly follow "Show yamllint version"')

    def test_d08_check_not_always(self):
        del self.d08_run("Check D08 result file")[0]["when"]
        self.rejected_by("result file check must always run")

    def test_d08_artifact_upload_added(self):
        self.c["consumer_expanded"]["jobs"][self.D08]["steps"].append(
            {"store_artifacts": {"path": "/tmp", "destination": "extra"}})
        self.rejected_by("the steps the UI will show differ from the step list the record must hold")

    def test_d08_checkout_removed_after_expansion(self):
        steps = self.c["consumer_expanded"]["jobs"][self.D08]["steps"]
        steps[:] = [step for step in steps if step != "checkout" and not (isinstance(step, dict) and "checkout" in step)]
        self.rejected_by("the steps the UI will show differ from the step list the record must hold")

    def test_d08_step_without_a_known_ui_name(self):
        self.c["consumer_expanded"]["jobs"][self.D08]["steps"].insert(1, {"restore_cache": {"key": "d08"}})
        self.rejected_by('step "restore_cache" has no known name in the CircleCI UI')

    def test_consumer_suite_removed(self):
        self.c["consumer_suites"].clear()
        self.rejected_by("Consumer template suites changed")

    def test_consumer_pin_removed(self):
        del self.c["manifest"]["feature_suite_sha256"]["consumer/config.template.yml"]
        self.rejected_by("Feature-owned verification is not pinned: consumer/config.template.yml")

    def test_v230_consumer_workflow_and_count_controls(self):
        self.consumer_change(lambda doc: doc["workflows"]["consumer-acceptance"]["jobs"].remove("k5-execute-only"))
        self.rejected_by("Consumer workflows changed")

    def test_v230_route_install_arguments(self):
        self.consumer_change(lambda doc: next(step["yamllint/install"] for step in doc["jobs"]["k1-venv"]["steps"]
                             if isinstance(step, dict) and "yamllint/install" in step).pop("python_path"))
        self.rejected_by("k1-venv: consumer route steps or inputs changed")

    def test_v230_compiled_failure_and_output_steps(self):
        jobs = self.c["consumer_expanded"]["jobs"]
        for name in ("k2-lint-error", "k4-managed"):
            run = contract.runs(jobs[name], "Check consumer evidence")[0]
            with self.subTest(job=name), patch.dict(run, {"when": "on_success"}):
                self.rejected_by("expanded steps, conditions or parameter delivery changed")
        action = contract.runs(jobs["k5-execute-only"], "Show yamllint version")[-1]
        with patch.dict(action["environment"], {"PARAM_VENV_PATH": "/another/venv"}):
            self.rejected_by("expanded steps, conditions or parameter delivery changed")

    def test_v230_consumer_published_step_and_observer_boundaries(self):
        job = self.c["consumer_expanded"]["jobs"]["k4-managed"]
        for name in ("Identify the runtime and prepare fixtures", "Install yamllint", "Check consumer evidence"):
            run = contract.runs(job, name)[0]
            with self.subTest(step=name), patch.dict(run, {"command": "true"}):
                self.rejected_by("expanded steps, conditions or parameter delivery changed")

    def test_v230_checks_discovered_counts_and_judgment_assets(self):
        with patch.dict(self.c["consumer_suite_counts"], {"test-consumer-routes.py": 13}):
            self.rejected_by("Consumer test discovery, manifest or count changed")
        pins = self.c["manifest"]["feature_suite_sha256"]
        for name in ("consumer_evidence.py", "judge-consumer.py", "test-consumer-routes.py",
                     "consumer/k2-lint-error-record.template.json", "consumer/k4-managed-record.template.json"):
            with self.subTest(name=name), patch.dict(pins):
                del pins[name]
                self.rejected_by("Feature-owned verification is not pinned")

    def test_release_suite_removed(self):
        self.c["release_suites"].clear()
        self.rejected_by("Release comparison suites changed")

    def test_release_suite_count_changed(self):
        self.c["release_suites"][0] = ("test-compare-orbs.py", 11)  # v2.2.0
        self.rejected_by("Release comparison suites changed")

    def test_release_discovery_and_manifest_must_match_the_scheduled_count(self):
        for counts in (self.c["release_suite_counts"], self.c["manifest"]["release_suites"]):
            with patch.dict(counts, {"test-compare-orbs.py": 11}):
                self.rejected_by("Release test discovery, manifest or count changed")

    def test_release_and_consumer_suites_must_run_in_their_assigned_pairs(self):
        for pair, suites in self.c["schedules"].items():
            assigned = contract.RELEASE_SUITES + (contract.CONSUMER_SUITES if pair.endswith("3.14") else [])
            for suite in assigned:
                with self.subTest(pair=pair, suite=suite), patch.dict(self.c["schedules"]):
                    self.c["schedules"][pair] = [item for item in suites if item != suite]
                    self.rejected_by("Compatibility suite schedule changed")

    def test_release_assets_require_current_pins(self):
        pins = self.c["manifest"]["feature_suite_sha256"]
        for name in ("compare-orbs.py", "test-compare-orbs.py", "RELEASE_V2_3_0.md"):
            with self.subTest(missing=name), patch.dict(pins):
                del pins[name]
                self.rejected_by("Feature-owned verification is not pinned: " + name)
            with self.subTest(stale=name), patch.dict(pins, {name: "0" * 64}):
                self.rejected_by("Feature-owned verification changed without updating its evidence: " + name)

    def test_release_default_and_full_document_references_reject_the_previous_minor(self):
        stale = "orbss/yamllint@2.2.0"
        with patch.dict(self.c, comparison_target=stale):
            self.rejected_by("Release comparison default target changed")
        text = "Use orbss/yamllint@2.3.0\n```yaml\norbs:\n  yamllint: orbss/yamllint@2.3.0\n```\n"
        for original, changed, message in (("Use orbss/yamllint@2.3.0", "Use " + stale, "README reference"),
                                            ("yamllint: orbss/yamllint@2.3.0", "yamllint: " + stale, "README config"),
                                            ("yamllint: orbss/yamllint@2.3.0", "old: " + stale, "README config")):
            with self.subTest(changed=changed), patch.dict(self.c, readme_refs=contract.readme_references(
                    text.replace(original, changed))):
                self.rejected_by(message)
        with patch.dict(self.c["example_refs"], {"base_python": stale}):
            self.rejected_by("Source example base_python must import")
        with patch.dict(self.c["example_refs"]):
            del self.c["example_refs"]["base_python"]
            self.rejected_by("Source and packed example lists differ")


if __name__ == "__main__":
    unittest.main()

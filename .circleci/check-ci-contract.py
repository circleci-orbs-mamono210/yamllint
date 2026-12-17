#!/usr/bin/env python3
"""Check source -> packed -> compiled configuration and the publication gate.

The probe config is compiled only; it is never submitted as a workflow.
The verified injected.yml is the exact file submitted by orb-tools/continue.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
EXECUTE_PATHS = {"python_path": "PARAM_PYTHON_PATH", "venv_path": "PARAM_VENV_PATH"}
DISPLAY = "Show yamllint version"
BODY = "Execute yamllint"
DISPLAY_PREFIX = "#!/bin/bash\nset -- --show-version\n"
PARAMETERS = {
    **EXECUTE_PATHS,
    "targets": "PARAM_TARGETS", "config_file": "PARAM_CONFIG_FILE",
    "config_data": "PARAM_CONFIG_DATA", "strict": "PARAM_STRICT",
    "no_warnings": "PARAM_NO_WARNINGS", "list_files": "PARAM_LIST_FILES",
    "format": "PARAM_FORMAT", "output_file": "PARAM_OUTPUT_FILE",
}
TAG_FILTER = "/^v[0-9]+\\.[0-9]+\\.[0-9]+$/"
CONFIG_PATH = "/tmp/yamllint-phase5/injected.yml"
PREPARE_COMMAND = "bash .circleci/prepare-ci-contract.sh /tmp/yamllint-phase5-packed/orb_source.tar.gz"
INSTALL_PARAMETERS = {"version": "PARAM_VERSION", **EXECUTE_PATHS}
INSTALL_PROBES = [
    {}, {"version": "1.37.1"}, {"version": "1.38.0"},
    {"python_path": "/opt/base python/bin/python3"},
    {"version": "1.37.1", "python_path": "/opt/alternate/bin/python3"},
    {"venv_path": ""},
    {"venv_path": "env dir/-$HOME venv"},
    {"version": "1.38.0", "python_path": "/opt/base python/bin/python3", "venv_path": "/tmp/new venv"},
]
PROBES = [
    {},
    dict(targets="first path.yml\n--version\n./-\n", config_data='extends: "default"\nrules: {}\n',
         strict=True, no_warnings=True, list_files=True, format="parsable"),
    dict(targets="second.yml", config_file="config with spaces.yml", strict=True,
         no_warnings=False, list_files=False, format="standard"),
    dict(targets="-", config_file="settings.yml", config_data="relaxed", strict=False,
         no_warnings=True, list_files=True, format="invalid-format"),
    # #5510: non-default output_file values, compiled only.
    dict(targets="first.yml\nsecond dir/", strict=True, format="parsable",
         output_file="results dir/-lint \"result\" 'q' 結果 $HOME ~ *.txt"),
    dict(targets="third.yml", config_data="relaxed", no_warnings=True, list_files=True,
         output_file="/tmp/absolute result.txt\nsecond line"),
    dict(format="standard", output_file=""),
    dict(python_path="", venv_path=""),
    dict(python_path="/opt/base python/bin/python3"),
    dict(venv_path="env dir/-$HOME venv"),
    dict(python_path="/opt/base python/bin/python3", venv_path="env dir/-$HOME venv"),
]
NAME = "-<< matrix.yamllint-version >>-py<< matrix.python-version >>"
# (source job, workflow alias, expanded name prefix, manifest pin of the source job)
MATRICES = (
    ("compatibility-tests", "compatibility-matrix", "compatibility", "boolean_runtime_job_sha256"),
    ("output-file-tests", "output-file-matrix", "output-file", "output_runtime_job_sha256"),
)
# Every behavior suite of each fixed pair (run-compatibility.py SUITES), with its test count.
MATRIX_SUITES = [
    ("test-config-data.py", 15), ("test-no-warnings.py", 9), ("test-list-files.py", 17),
    ("test-combinations.py", 3), ("test-boolean-runtime.py", 5), ("test-output-file.py", 20),
    ("test-output-destination.py", 13), ("test-output-phase1.py", 8), ("test-output-runtime.py", 23),
    ("test-install-python-path.py", 11), ("test-create-venv.py", 15), ("test-install-venv.py", 8),
    ("test-execute-environment.py", 8), ("test-execute-routes.py", 5), ("test-k4-observer.py", 2),
    ("test-output-routes.py", 5),
]
CONSUMER_SUITES = [("test-consumer-template.py", 18), ("test-consumer-routes.py", 14)]  # Python 3.14 pairs (run-compatibility.py)
RELEASE_SUITES = [("test-compare-orbs.py", 15)]  # every pair (run-compatibility.py)
RELEASE_ORB = "orbss/yamllint@2.3.0"
ROUTE_ONLY_SUITES = {"test-route-faults.py": 4, "test-install-faults.py": 6, "test-k4-window.py": 5}
PINNED = ("prepare-consumer.py", "verify-consumer-d08.py", "test-consumer-template.py",
          "consumer/config.template.yml", "consumer/d08-record.template.json",
          "consumer_routes.py", "consumer_evidence.py", "verify-consumer-routes.py", "judge-consumer.py",
          "consumer/k2-lint-error-record.template.json", "consumer/k4-managed-record.template.json",
          "test-consumer-routes.py", "CONSUMER_V2_3_0.md", "check-ci-contract.py",
          "test-ci-contract.py", "run-compatibility.py", "compare-orbs.py", "test-compare-orbs.py", "RELEASE_V2_3_0.md",
          "test-target-boundaries.py", "test-config-data.py", "test-no-warnings.py", "test-list-files.py",
          "test-boolean-runtime.py", "verify-boolean-parameters.py", "test-output-file.py",
          "test-output-destination.py", "test-output-phase1.py", "test-output-runtime.py",
          "verify-output-file.py", "test-install-python-path.py", "verify-install-r1-ubuntu.sh",
          "test-create-venv.py", "test-install-venv.py", "verify-install-r2-ubuntu.sh",
          "test-execute-environment.py", "test-execute-routes.py", "test-k4-observer.py", "k4-pip-observer.py",
          "test-output-routes.py", "route-evidence.py", "route-observer.py", "run-route-suites.py",
          *ROUTE_ONLY_SUITES)
LEGACY_JOBS = {"command-tests", "resource-class-test", "custom-image-test", "install-command-test",
               "install-version-test", "negative-test", "targets-test", "config-file-test", "strict-test",
               "format-test", "combined-parameters-test"}
# Only the additional route jobs run the controlled Phase 4 faults.
ROUTE_JOBS = {
    "route-e01-r2": ("route-r2", "cimg/python:3.14", (
        "test-install-venv.py", "test-k4-observer.py", "test-output-routes.py", "test-route-faults.py", "test-install-faults.py")),
    "route-e02-r2": ("route-r2", "cimg/python:3.13", (
        "test-create-venv.py", "test-output-routes.py", "test-route-faults.py", "test-install-faults.py")),
    "route-e03-r2": ("route-r2", "ubuntu:22.04", ("test-create-venv.py", "test-route-faults.py", "test-install-faults.py")),
    "route-e04-r2": ("route-r2", "ubuntu:24.04", (
        "test-install-venv.py", "test-route-faults.py", "test-install-faults.py", "test-k4-window.py")),
    "route-e03-r1": ("route-e03-r1", "ubuntu:22.04", ("test-install-python-path.py", "test-install-faults.py")),
    "route-e01-execute-only": ("route-e01-execute-only", "cimg/python:3.14", (
        "test-execute-environment.py", "test-execute-routes.py", "test-route-faults.py")),
}
OUTPUT_PREPARE = "Prepare output_file fixtures and step observer"
OUTPUT_FINISH = "Verify output_file observations"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def load(path):
    return yaml.safe_load(Path(path).read_text())


def runs(job, name):
    return [step["run"] for step in job["steps"] if isinstance(step, dict)
            and isinstance(step.get("run"), dict) and step["run"].get("name") == name]


def calls(job, command):
    result = []
    for step in job["steps"]:
        if step == command:
            result.append({})
        elif isinstance(step, dict) and command in step:
            result.append(step[command] or {})
    return result


def workflow_jobs(config, workflow, *, callers=None):
    """Index by display name, checking the original caller before discarding it."""
    workflows = config["workflows"]
    require(set(workflows) - {"version"} == {workflow} and set(workflows[workflow]) == {"jobs"},
            f"Expected only the unconditional {workflow} workflow")
    entries = workflows[workflow]["jobs"]
    result = {}
    for entry in entries:
        require(isinstance(entry, dict) and len(entry) == 1, "Named workflow entries required")
        name, options = next(iter(entry.items()))
        require(isinstance(options, dict), "Workflow options required")
        key = options.get("name", name)
        if callers is not None:
            require(name == callers.get(key, key), f"Unexpected caller for {key}")
        require(key not in result, "Duplicate workflow job")
        result[key] = options
    return result


def require_dependencies(job, expected, expanded=False):
    require(isinstance(job.get("requires"), list), "Missing success dependencies")
    require(all(isinstance(x, str) for x in job["requires"]), "Failure-tolerant requires is forbidden")
    require(len(job["requires"]) == len(expected) and set(job["requires"]) == set(expected), "Required job missing or unexpected dependency")
    if expanded or "upstream" in job:
        require(job.get("upstream") == {name: ["success"] for name in expected}, "Non-success upstream gate")


def verify_release(config, required, expanded=False):
    # Matrix and route aliases become job names in the compiled configuration.
    callers = {}
    if not expanded:
        callers.update({prefix + NAME: source for source, _, prefix, _ in MATRICES})
        callers.update({name: spec[0] for name, spec in ROUTE_JOBS.items()})
    jobs = workflow_jobs(config, "test-deploy", callers=callers)
    expected = set(required) | {"orb-tools/pack", "orb-tools/publish"}
    if not expanded:
        for _, alias, prefix, _ in MATRICES:
            expected.remove(alias)
            expected.add(prefix + NAME)
    require(set(jobs) == expected, "Unexpected release workflow jobs")
    require_dependencies(jobs["orb-tools/pack"], required, expanded)
    require_dependencies(jobs["orb-tools/publish"], ["orb-tools/pack"], expanded)
    for name, options in jobs.items():
        if name == "orb-tools/publish":
            require(options.get("context") == "CIRCLECI_ORBS", "Publish context mismatch")
            require(options.get("filters") == {"branches": {"ignore": "/.*/"},
                                               "tags": {"only": TAG_FILTER}}, "Publish filter widened")
            if not expanded:
                require(options.get("pub_type") == "production", "Development publish forbidden")
                require(options.get("orb_name") == "orbss/yamllint", "Unexpected publication target")
        else:
            require("context" not in options, "Context leaked to a non-publish job")
            require(options.get("filters") == {"tags": {"only": "/.*/"}}, "Prerequisite tag reachability changed")
    if expanded:
        publishing = runs(config["jobs"]["orb-tools/publish"], "Publishing Orb Release")
        require(len(publishing) == 1, "Expected one publication step")
        env = publishing[0]["environment"]
        require(env["ORB_VAL_PUB_TYPE"] == "production" and env["ORB_VAL_ORB_NAME"] == "orbss/yamllint",
                "Expanded publication target/type changed")
        require(env["ORB_VAL_TAG_PATTERN"] == TAG_FILTER[1:-1], "Expanded tag guard changed")


def resolve(value, parameters):
    if not isinstance(value, str):
        return value
    for key, item in parameters.items():
        value = re.sub(r"<<\s*parameters\." + re.escape(key) + r"\s*>>", str(item), value)
    return value


def expected_environment(command, values):
    require(set(values) <= set(PARAMETERS), "Unknown execute parameter")
    return {env: values.get(name, command["parameters"][name]["default"])
            for name, env in PARAMETERS.items()}


def verify_save_launches(script):
    calls = [line.strip() for line in script.splitlines() if '"${ORB_OUTPUT_HELPER}" ' in line]
    helper = 'python3 -I -c "${ORB_OUTPUT_HELPER}" '
    expected = ('OUTPUT_TOKEN="$(' + helper + "prepare ", "run_yamllint | " + helper + "forward ", helper + "finalize ")
    require(len(calls) == len(expected) and all(line.startswith(start) for line, start in zip(calls, expected)),
            "Save helpers must use PATH python3 with -I for all three phases")


def verify_expanded_job(source, expanded, command, execute_script, install_script, parameters=None):
    parameters = parameters or {}
    wanted = calls(source, "yamllint/execute")
    actual = runs(expanded, BODY)
    require(len(actual) == len(wanted), "Execute step count mismatch")
    display = runs(expanded, DISPLAY)
    require(len(display) == len(wanted), "Display step count mismatch")
    steps = expanded["steps"]
    pairs = [i for i, item in enumerate(steps) if isinstance(item, dict)
             and isinstance(item.get("run"), dict) and item["run"].get("name") == DISPLAY]
    for i, values, shown, step in zip(pairs, wanted, display, actual):
        require(i + 1 < len(steps) and isinstance(steps[i + 1], dict) and steps[i + 1].get("run") is step,
                "Display must immediately precede its execute step")
        require(all(r.get("when", "on_success") == "on_success" and not r.get("background", False)
                    for r in (shown, step)), "Display and execute must run in order on success")
        values = {key: resolve(value, parameters) for key, value in values.items()}
        require(step["command"] == execute_script, "Expanded execute script differs from tested source")
        verify_save_launches(step["command"])
        expected = expected_environment(command, values)
        require(step["environment"] == expected, "Expanded execute mapping mismatch")
        require(shown["command"].rstrip("\n") == (DISPLAY_PREFIX + execute_script).rstrip("\n"),
                "Expanded display script differs from tested source")
        require(shown["environment"] == {env: expected[env] for env in EXECUTE_PATHS.values()},
                "Expanded display mapping mismatch")
    wanted = calls(source, "yamllint/install")
    actual = runs(expanded, "Install yamllint")
    require(len(actual) == len(wanted), "Install step count mismatch")
    for values, step in zip(wanted, actual):
        require(step["command"] == install_script, "Expanded install script mismatch")
        require(set(values) <= set(INSTALL_PARAMETERS), "Unknown install parameter")
        expected = {env: resolve(values.get(key, ""), parameters) for key, env in INSTALL_PARAMETERS.items()}
        require(step["environment"] == expected, "Expanded install mapping mismatch")


# The canonical steps of orbss/orb-lint@0.3.0 with its default CLI ref.
# Pin the compiled steps as well as the invocation: allow exactly the temporary version check for #5642.
ORB_LINT_STEPS_SHA256 = "ffbb249c97cd6fcff22bb1ea51a5bce569d0b27c3878e6b00943e7ac0bd4f919"


def verify_setup(source, expanded):
    prerequisites = {"orb-tools/lint", "orb-tools/pack", "orb-tools/review", "shellcheck/check"}
    names = prerequisites | {"orb-tools/continue", "orb-lint"}
    require(source.get("setup") is True, "Setup mode required")
    imports = {name: ref for name, ref in source["orbs"].items()
               if isinstance(ref, str) and ref.startswith("orbss/orb-lint@")}
    require(imports == {"orb-lint": "orbss/orb-lint@0.3.0"}, "Unexpected orb-lint import")
    for config, compiled in ((source, False), (expanded, True)):
        callers = {} if compiled else {"orb-lint": "orb-lint/lint"}
        jobs = workflow_jobs(config, "lint-pack", callers=callers)
        require(set(jobs) == names, "Setup checks changed")
        require_dependencies(jobs["orb-tools/continue"], prerequisites, expanded=compiled)
        for name, job in jobs.items():
            require("context" not in job, "Context in setup workflow")
            if name != "orb-tools/continue":
                require("requires" not in job and "upstream" not in job, "Setup dependency added")
            if name != "orb-lint":
                require(job.get("filters") == {"tags": {"only": "/.*/"}}, "Setup tag reachability changed")
        lint = {"filters": {"tags": {"ignore": "/.*/"}}}
        if not compiled:
            lint["name"] = "orb-lint"
            # This verification commit alone requires the exact measurement step.
            post = jobs["orb-lint"].get("post-steps")
            require(digest(post) == "422f772e93bf85737ee6dc1d38a0c2ecd804a91891598b647e2c8ac5cc2cf89d",
                    "Unexpected orb-lint invocation")
            lint["post-steps"] = post
        require(jobs["orb-lint"] == lint, "Unexpected orb-lint invocation")
    require(set(expanded["jobs"]) == names, "Expanded setup jobs changed")
    lint_job = expanded["jobs"]["orb-lint"]
    require(set(lint_job) == {"docker", "steps"} and lint_job["docker"] == [{"image": "cimg/python:3.12"}],
            "Expanded orb-lint execution environment changed")
    require(digest(lint_job["steps"]) == ORB_LINT_STEPS_SHA256, "Expanded orb-lint steps changed")
    continuation = workflow_jobs(source, "lint-pack")["orb-tools/continue"]
    require(continuation["config_path"] == CONFIG_PATH, "Unverified continuation input")
    require(continuation["inject_orb"] is False and continuation["attach_workspace"] is False
            and continuation["checkout"] is False, "Continuation could overwrite verified input")
    job = expanded["jobs"]["orb-tools/continue"]
    prepare = runs(job, "Verify source, packed Orb, expanded config and release boundary")
    require(len(prepare) == 1 and prepare[0]["command"] == PREPARE_COMMAND, "Contract verifier bypassed")
    steps = [step["run"] for step in job["steps"] if isinstance(step, dict)
             and isinstance(step.get("run"), dict)]
    continuing = runs(job, "Continuing To Orb Testing And Deployment")
    require(len(continuing) == 1 and steps.index(prepare[0]) < steps.index(continuing[0]), "Verifier must run first")
    require(prepare[0].get("when", "on_success") == "on_success", "Verifier may be skipped")
    env = continuing[0]["environment"]
    require(env["ORB_VAL_CONTINUE_CONFIG_PATH"] == CONFIG_PATH and env["ORB_VAL_INJECT_ORB"] is False,
            "Expanded continuation input mismatch")


def verify_runtime_steps(context, job, version, python, name="compatibility-tests",
                         pin="boolean_runtime_job_sha256"):
    """Every matrix pair must execute the complete ordered observation of its source job."""
    source = context["source"]["jobs"][name]
    require(digest(source) == context["manifest"][pin],
            "Required runtime cases, typed parameters or observer steps changed")
    parameters = {"yamllint-version": version, "python-version": python}
    # Official expansion represents job environment as a list of singleton maps.
    environment = job.get("environment")
    if isinstance(environment, list):
        require(all(isinstance(item, dict) and len(item) == 1 for item in environment),
                "Invalid expanded environment")
        entries = [next(iter(item.items())) for item in environment]
        require(len(dict(entries)) == len(entries), "Duplicate runtime environment variable")
        environment = dict(entries)
    require(environment == {
        "VERIFICATION_SCOPE": "source", "VERIFICATION_IMAGE": f"cimg/python:{python}",
        "EXPECTED_YAMLLINT": version}, "Runtime identity environment changed")
    expected = []
    for step in source["steps"]:
        if isinstance(step, dict) and "run" in step:
            expected.append((step["run"]["name"], resolve(step["run"]["command"], parameters), False))
        else:
            name = step if isinstance(step, str) else next(iter(step))
            if name in ("yamllint/install", "yamllint/execute"):
                for command_step in context["packed"]["commands"][name.split("/")[1]]["steps"]:
                    run = command_step["run"]
                    expected.append((run["name"], run["command"].replace("\\<<", "<<"), True))
    actual = [step["run"] for step in job["steps"] if isinstance(step, dict) and "run" in step]
    require(len(actual) == len(expected), "Runtime observation step missing or duplicated")
    for run, (name, command, orb_step) in zip(actual, expected):
        require(isinstance(run, dict) and run.get("name") == name, "Runtime observation reordered")
        require(run.get("command", "").strip() == command.strip(), "Runtime observer/script bypassed")
        require(run.get("when", "on_success") == "on_success" and not run.get("background", False),
                "Runtime checks must complete successfully before packing")
        if not orb_step:
            require(not run.get("environment"), "Observer must not normalize parameter values")


def load_script(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / ".circleci" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def discovered_counts(suites):
    return {name: unittest.defaultTestLoader.loadTestsFromModule(load_script(name[:-3])).countTestCases()
            for name, _ in suites}


def yamllint_import(config):
    imports = config.get("orbs") if isinstance(config, dict) else None
    return imports.get("yamllint") if isinstance(imports, dict) else None


def readme_references(text):
    mentions = {}
    for number, line in enumerate(text.splitlines(), 1):
        refs = re.findall(r"orbss/yamllint@[\w.:+-]*", line)
        if refs:
            mentions[number] = refs
    imports = {}
    for block in re.finditer(r"^```(?:yaml|yml)[ \t]*\n(.*?)^```[ \t]*$", text, re.M | re.S):
        config = yaml.safe_load(block[1])
        if isinstance(config, dict) and ("orbs" in config or "workflows" in config):
            imports[text.count("\n", 0, block.start()) + 1] = yamllint_import(config)
    return {"mentions": mentions, "imports": imports}


def verify_release_references(c):
    require(c["comparison_target"] == RELEASE_ORB, "Release comparison default target changed")
    readme = c["readme_refs"]
    require(readme["imports"] and readme["mentions"], "README release references missing")
    for line, ref in readme["imports"].items():
        require(ref == RELEASE_ORB, f"README config at line {line} must import {RELEASE_ORB}")
    for line, refs in readme["mentions"].items():
        require(all(ref == RELEASE_ORB for ref in refs), f"README reference at line {line} must be {RELEASE_ORB}")
    examples = c["example_refs"]
    packed = c["packed"].get("examples", {})
    require(examples and examples.keys() == packed.keys(), "Source and packed example lists differ or are empty")
    for name, ref in examples.items():
        require(ref == RELEASE_ORB, f"Source example {name} must import {RELEASE_ORB}")
        require(yamllint_import(packed[name].get("usage")) == RELEASE_ORB,
                f"Packed example {name} must import {RELEASE_ORB}")


def verify_consumer(context):
    """#5512: the published-consumer template, generated for this revision as a provisional
    release commit and compiled with the packed Orb in place of the registry reference.
    This is a structure check only; it is not a run of the published Orb."""
    consumer = load_script("prepare-consumer")
    for name in consumer.routes.FAILURES:
        path = ROOT / ".circleci/consumer" / (name + "-record.template.json")
        require(json.loads(path.read_text()) == consumer.routes.record_template(name),
                "Consumer UI step list or blank fields changed: " + name)
    config = context["consumer"]
    release = config["jobs"]["minimal"]["environment"]["RELEASE_COMMIT"]
    consumer.check_config(config, context["source"], release)
    require(context["consumer_text"] == consumer.generate(release),
            "Consumer configuration is not the template with only the release commit replaced")
    inline = copy.deepcopy(config)
    inline["orbs"]["yamllint"] = context["packed"]
    require(context["consumer_inline"] == inline, "Compiled consumer input is not the template plus the packed Orb")
    consumer.check_expanded(context["consumer_expanded"], config, context["packed"])


def verify_pins(manifest):
    pins = manifest["feature_suite_sha256"]
    missing = [name for name in PINNED if name not in pins]
    require(not missing, "Feature-owned verification is not pinned: " + ", ".join(missing))
    for name, sha in pins.items():
        require(hashlib.sha256((ROOT / ".circleci" / name).read_bytes()).hexdigest() == sha,
                "Feature-owned verification changed without updating its evidence: " + name)


def verify_output_job(job):
    """The output_file job must keep its observer around every typed execute call."""
    names = [step["run"].get("name") for step in job["steps"]
             if isinstance(step, dict) and isinstance(step.get("run"), dict)]
    executes = calls(job, "yamllint/execute")
    require(names.count(OUTPUT_PREPARE) == 1 and names.count(OUTPUT_FINISH) == 1
            and names[-1] == OUTPUT_FINISH and names.index(OUTPUT_PREPARE) < names.index(OUTPUT_FINISH),
            "output_file step observer bypassed")
    require(len([n for n in names if n.startswith("Observe ")]) == len(executes),
            "Every observed execute call needs its Observe step")
    require(any(values.get("output_file") for values in executes)
            and any(not values.get("output_file") for values in executes),
            "Both saving-enabled and saving-disabled real steps are required")


def verify_route_jobs(c):
    counts = {**dict(MATRIX_SUITES), **ROUTE_ONLY_SUITES}
    schedules = {name: {suite: counts[suite] for suite in suites}
                 for name, (_, _, suites) in ROUTE_JOBS.items()}
    require(c["manifest"]["route_suites"] == schedules, "Additional job suite assignment or count changed")
    source_workflow = c["source"]["workflows"]["test-deploy"]["jobs"]
    pins = c["manifest"]["route_job_sha256"]
    templates = {template for template, _, _ in ROUTE_JOBS.values()}
    require(set(pins) == templates, "Additional source job pins changed")
    for name, (template, image, _) in ROUTE_JOBS.items():
        source = c["source"]["jobs"][template]
        options = {"filters": {"tags": {"only": "/.*/"}}}
        params = {}
        if template != name:
            params = {"image": image, "route-job": name}
            options.update(name=name, **params)
        require({template: options} in source_workflow, "Additional workflow job or parameters changed: " + name)
        require(digest(source) == pins[template], "Additional source job changed: " + template)
        job = c["expanded"]["jobs"][name]
        require(job["docker"] == [{"image": image}] and job["resource_class"] == "small",
                "Additional image or resource class changed: " + name)
        environment = job["environment"]
        if isinstance(environment, list):
            require(len(environment) == 2 and all(len(item) == 1 for item in environment),
                    "Unexpected additional job environment")
            environment = {key: value for item in environment for key, value in item.items()}
        require(environment == {"ROUTE_JOB": name, "ROUTE_IMAGE": image}, "Additional job identity changed")
        verify_expanded_job(source, job, c["command"], c["execute_script"], c["install_script"], params)
        expected = []
        for step in source["steps"]:
            if isinstance(step, dict) and "yamllint/execute" in step:
                expected.extend((DISPLAY, BODY))
            elif isinstance(step, dict) and "yamllint/install" in step:
                expected.append("Install yamllint")
            else:
                expected.append(step)
        require(len(expected) == len(job["steps"]), "Additional job step count changed: " + name)
        for planned, compiled in zip(expected, job["steps"]):
            if planned in (DISPLAY, BODY, "Install yamllint"):
                require(set(compiled) == {"run"} and set(compiled["run"]) == {"name", "command", "environment"}
                        and compiled["run"]["name"] == planned, "Additional Orb step reordered or conditional")
            else:
                require(planned == compiled, "Additional user step, suite runner or artifact changed: " + name)
        runner = "/usr/bin/python3" if name == "route-e03-r1" else "/tmp/yamllint-route/A/bin/python"
        suite_step = {"run": {"name": "Run the assigned L1 and L4 suites",
                              "command": runner + " -I .circleci/run-route-suites.py"}}
        artifacts = {"store_artifacts": {"path": "/tmp/yamllint-route/evidence", "destination": "route-verification"}}
        require(job["steps"][-2:] == [suite_step, artifacts], "Required route suites or evidence missing")
        require(workflow_jobs(c["expanded"], "test-deploy")[name] == {"filters": options["filters"]},
                "Additional job gained workflow conditions or overrides")


def read_context(directory):
    directory = Path(directory)
    runner = load_script("run-compatibility")
    manifest = json.loads((ROOT / ".circleci/compatibility-contract.json").read_text())
    return dict(
        suites=runner.SUITES, consumer_suites=runner.CONSUMER_SUITES, release_suites=runner.RELEASE_SUITES,
        consumer_suite_counts=discovered_counts(CONSUMER_SUITES), release_suite_counts=discovered_counts(RELEASE_SUITES),
        schedules={f"{version}-py{python}": runner.scheduled_suites(version, python)
                   for version in manifest["versions"] for python in manifest["python_versions"]},
        comparison_target=load_script("compare-orbs").TARGET,
        readme_refs=readme_references((ROOT / "README.md").read_text(encoding="utf-8")),
        example_refs={path.stem: yamllint_import(load(path).get("usage"))
                      for path in sorted((ROOT / "src/examples").iterdir()) if path.suffix in (".yml", ".yaml")},
        consumer_text=(directory / "consumer-config.yml").read_text(encoding="utf-8"),
        consumer=load(directory / "consumer-config.yml"), consumer_inline=load(directory / "consumer-inline.yml"),
        consumer_expanded=load(directory / "consumer-expanded.yml"),
        source=load(ROOT / ".circleci/test-deploy.yml"), setup=load(ROOT / ".circleci/config.yml"),
        command=load(ROOT / "src/commands/execute.yml"),
        install=load(ROOT / "src/commands/install.yml"),
        executor=load(ROOT / "src/executors/default.yml"),
        execute_script=(ROOT / "src/scripts/execute.sh").read_text(),
        install_script=(ROOT / "src/scripts/install.sh").read_text(),
        manifest=manifest,
        packed=load(directory / "orb.yml"), injected=load(directory / "injected.yml"),
        expanded=load(directory / "expanded.yml"), setup_expanded=load(directory / "setup-expanded.yml"),
        probe=load(directory / "parameter-probes.yml"), probe_expanded=load(directory / "parameter-probes-expanded.yml"),
    )


def verify_command_definitions(c):
    command = c["command"]
    require(set(command["parameters"]) == set(PARAMETERS), "Public parameter set changed")
    require(all(command["parameters"][key]["type"] == "string"
                and command["parameters"][key]["default"] == "" for key in EXECUTE_PATHS),
            "Public execute path defaults or types changed")
    include = "<<include(scripts/execute.sh)>>"
    display = runs(command, DISPLAY)
    require(len(display) == 1 and display[0]["command"].rstrip("\n") == DISPLAY_PREFIX + include
            and display[0]["environment"] == {env: f"<< parameters.{key} >>" for key, env in EXECUTE_PATHS.items()},
            "Source display step or parameter mapping changed")
    source_run = runs(command, BODY)
    require(len(source_run) == 1 and source_run[0]["command"] == include
            and command["steps"] == [{"run": display[0]}, {"run": source_run[0]}], "Expected display then execute")
    require(source_run[0]["environment"] == {env: f"<< parameters.{name} >>" for name, env in PARAMETERS.items()},
            "Source parameter mapping changed")
    install = c["install"]
    require(set(install["parameters"]) == set(INSTALL_PARAMETERS)
            and all(p.get("type") == "string" and p.get("default") == "" for p in install["parameters"].values()),
            "Public install parameter contract changed")
    install_run = runs(install, "Install yamllint")
    require(len(install_run) == 1 and install_run[0]["command"] == "<<include(scripts/install.sh)>>"
            and install_run[0]["environment"] == {env: f"<< parameters.{key} >>" for key, env in INSTALL_PARAMETERS.items()},
            "Source install step or parameter mapping changed")
    for name, script, definition in (("execute", c["execute_script"], command),
                                     ("install", c["install_script"], c["install"])):
        packed = c["packed"]["commands"][name]
        require(packed["parameters"] == definition["parameters"], "Packed API differs from source")
        body = runs(packed, "Execute yamllint" if name == "execute" else "Install yamllint")
        require(len(body) == 1 and body[0]["command"].replace("\\<<", "<<") == script,
                "Packed script differs from tested source")
        require(body[0]["environment"] == runs(definition, body[0]["name"])[0]["environment"],
                "Packed parameter mapping mismatch")
        if name == "execute":
            verify_save_launches(body[0]["command"])
    packed_display = runs(c["packed"]["commands"]["execute"], DISPLAY)
    require(len(packed_display) == 1
            and packed_display[0]["command"].replace("\\<<", "<<").rstrip("\n")
            == (DISPLAY_PREFIX + c["execute_script"]).rstrip("\n"), "Packed display script mismatch")
    require(packed_display[0]["environment"] == display[0]["environment"], "Packed display mapping mismatch")
    require(c["packed"]["executors"]["default"] == c["executor"], "Packed executor mismatch")


def verify_parameter_probes(c):
    probe = c["probe"]["jobs"]["parameter-probe"]
    require(calls(probe, "yamllint/install") == INSTALL_PROBES, "Install parameter probe coverage changed")
    require(calls(probe, "yamllint/execute") == PROBES, "Parameter probe coverage changed")
    verify_expanded_job(probe, c["probe_expanded"]["jobs"]["parameter-probe"], c["command"],
                        c["execute_script"], c["install_script"])
    display = runs(c["probe_expanded"]["jobs"]["parameter-probe"], DISPLAY)
    for i, values in enumerate(PROBES):
        if values.get("python_path") and values.get("venv_path"):
            step = display[i]
            result = subprocess.run(["bash", "-c", step["command"]], env={"PATH": os.defpath, **step["environment"]},
                                    capture_output=True, text=True, timeout=10)
            require((result.returncode, result.stdout, result.stderr) == (2, "",
                    "yamllint Orb: environment: python_path and venv_path cannot both be non-empty; "
                    "yamllint was not run\n"), "Public display did not refuse both paths before lint")


def verify(context):
    c = context
    source, command, manifest = c["source"], c["command"], c["manifest"]
    legacy = manifest["legacy_job_sha256"]
    require(set(legacy) == LEGACY_JOBS, "Legacy integration job set changed")
    require(manifest["versions"] == ["1.37.1", "1.38.0"] and manifest["python_versions"] == ["3.13", "3.14"],
            "Fixed matrix axes changed")
    verify_command_definitions(c)
    injected = copy.deepcopy(source)
    require(injected["orbs"]["yamllint"] == {}, "Source must use inline Orb placeholder")
    injected["orbs"]["yamllint"] = c["packed"]
    require(c["injected"] == injected, "Continuation config is not source plus the checked packed Orb")
    for name, sha in legacy.items():
        require(digest(source["jobs"][name]) == sha, "Legacy job or Phase 1 shim changed: " + name)
        verify_expanded_job(source["jobs"][name], c["expanded"]["jobs"][name], command,
                            c["execute_script"], c["install_script"])
        metadata = runs(c["expanded"]["jobs"][name], "Record resolved runtime for this integration job")
        require(len(metadata) == 1 and metadata[0].get("when") == "always", "Missing default runtime record")
        env = metadata[0]["environment"]
        image = "cimg/python:3.13" if name == "custom-image-test" else "cimg/python:3.14"
        require(env["EVIDENCE_IMAGE"] == image and env["EVIDENCE_CASES"] == name, "Runtime case/image mismatch")
        require(env["EVIDENCE_REQUESTED_VERSION"] == ("1.37.1" if name == "install-version-test" else ""),
                "Default and fixed installation evidence conflated")
        require(c["expanded"]["jobs"][name]["docker"][0]["image"] == image, "Legacy image changed")
    require(c["expanded"]["jobs"]["resource-class-test"]["resource_class"] == "medium",
            "Custom resource class not propagated")
    require(c["suites"] == MATRIX_SUITES, "Fixed-matrix behavior suites changed")
    require(c["consumer_suites"] == CONSUMER_SUITES, "Consumer template suites changed")
    require(c["consumer_suite_counts"] == dict(CONSUMER_SUITES) == manifest["consumer_suites"],
            "Consumer test discovery, manifest or count changed")
    require(c["release_suites"] == RELEASE_SUITES, "Release comparison suites changed")
    require(c["release_suite_counts"] == dict(RELEASE_SUITES) == manifest["release_suites"],
            "Release test discovery, manifest or count changed")
    verify_release_references(c)
    verify_pins(manifest)
    verify_output_job(source["jobs"]["output-file-tests"])
    workflow = workflow_jobs(source, "test-deploy")
    required = []
    for source_name, alias, prefix, pin in MATRICES:
        matrix = workflow[prefix + NAME]["matrix"]
        require(matrix == {"alias": alias, "parameters": {
            "yamllint-version": manifest["versions"], "python-version": manifest["python_versions"]}},
            "Fixed matrix changed")
        for version in manifest["versions"]:
            for python in manifest["python_versions"]:
                name = f"{prefix}-{version}-py{python}"
                required.append(name)
                job = c["expanded"]["jobs"][name]
                require(job["docker"][0]["image"] == f"cimg/python:{python}", "Fixed image mismatch")
                require(job["resource_class"] == "small", "Default executor resource class changed")
                verify_expanded_job(source["jobs"][source_name], job, command,
                                    c["execute_script"], c["install_script"],
                                    {"yamllint-version": version, "python-version": python})
                verify_runtime_steps(c, job, version, python, source_name, pin)
                if source_name != "compatibility-tests":
                    continue
                expected_suites = list(MATRIX_SUITES)
                if version == "1.38.0" and python == "3.14":
                    expected_suites.insert(0, ("test-target-boundaries.py", 14))
                if python == "3.14":
                    expected_suites.extend(CONSUMER_SUITES)
                require(c["schedules"][f"{version}-py{python}"] == expected_suites + RELEASE_SUITES,
                        f"Compatibility suite schedule changed: {name}")
                checks = runs(job, "Run fixed-version feature, refusal and combination checks")
                expected = (f"python .circleci/run-compatibility.py --version {version} "
                            f"--python-version {python} --evidence-dir /tmp/yamllint-compatibility")
                require(len(checks) == 1 and " ".join(checks[0]["command"].split()) == expected,
                        "Fixed behavior/refusal verification bypassed")
    verify_route_jobs(c)
    verify_release(source, [*legacy, *(alias for _, alias, _, _ in MATRICES), *ROUTE_JOBS])
    verify_release(c["expanded"], [*legacy, *required, *ROUTE_JOBS], expanded=True)
    verify_parameter_probes(c)
    verify_setup(c["setup"], c["setup_expanded"])
    verify_consumer(c)
    return required


def identity():
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT, check=False).returncode != 0
    ci = os.environ.get("CIRCLECI") == "true"
    if ci:
        require(commit == os.environ.get("CIRCLE_SHA1") and not dirty, "CI checkout differs from claimed revision")
    fields = ("CIRCLE_SHA1", "CIRCLE_JOB", "CIRCLE_BUILD_URL", "CIRCLE_WORKFLOW_ID", "CIRCLE_PIPELINE_ID")
    return dict(kind="CircleCI" if ci else "local-supplementary", commit=commit, dirty=dirty,
                ci={key: os.environ.get(key, "") for key in fields})


def prepare(directory):
    directory.mkdir(parents=True, exist_ok=True)
    source = load(ROOT / ".circleci/test-deploy.yml")
    packed = load(directory / "orb.yml")
    require(source["orbs"]["yamllint"] == {}, "Expected inline placeholder")
    source["orbs"]["yamllint"] = packed
    (directory / "injected.yml").write_text(yaml.safe_dump(source, sort_keys=False))
    probe = dict(version=2.1, orbs=dict(yamllint=packed), jobs={"parameter-probe": {
        "executor": "yamllint/default", "steps": [
            *[{"yamllint/install": values} if values else "yamllint/install" for values in INSTALL_PROBES],
            *[{"yamllint/execute": values} for values in PROBES]]}},
        workflows={"compile-only": {"jobs": ["parameter-probe"]}})
    (directory / "parameter-probes.yml").write_text(yaml.safe_dump(probe, sort_keys=False))
    record = identity()
    (directory / "identity.json").write_text(json.dumps(record, indent=2) + "\n")
    # #5512: consumer template with this revision as a provisional release commit.
    consumer = load_script("prepare-consumer")
    text = consumer.generate(record["commit"])
    (directory / "consumer-config.yml").write_text(text, encoding="utf-8")
    (directory / "consumer-inline.yml").write_text(
        consumer.inline(text, (directory / "orb.yml").read_text(encoding="utf-8")), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("--evidence-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.evidence_dir)
        return
    context = read_context(args.evidence_dir)
    required = verify(context)  # includes the feature-owned file pins
    manifest = context["manifest"]
    record = dict(identity=identity(), result="configuration checks passed; behavior results are separate",
                  route_jobs=manifest["route_suites"], matrix_jobs=required, legacy_jobs=list(manifest["legacy_job_sha256"]),
                  matrix_suites=context["suites"], consumer_suites=context["consumer_suites"],
                  release_suites=context["release_suites"], discovered_release_tests=context["release_suite_counts"],
                  scheduled_suites=context["schedules"], release_target=context["comparison_target"],
                  readme_references=context["readme_refs"], example_references=context["example_refs"],
                  consumer_template="structure checked with the packed Orb inline; not a published-Orb run",
                  parameter_probes=PROBES, install_parameter_probes=INSTALL_PROBES,
                  inherited_verification=manifest, parameters=PARAMETERS,
                  files={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in args.evidence_dir.glob("*.yml")})
    (args.evidence_dir / "contract-result.json").write_text(json.dumps(record, indent=2) + "\n")
    print("Source, packed Orb, expanded mappings, matrix and publication gates: PASS")


if __name__ == "__main__":
    main()

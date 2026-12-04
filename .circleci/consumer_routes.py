"""The published consumer's five additional jobs and the evidence expected from each."""

import hashlib
import json
from pathlib import Path

ORB = 'orbss/yamllint@2.3.0'
BRANCH = 'verify/yamllint-v2.3.0'
OWNER = 'circleci-orbs-mamono210'
REPO = 'yamllint'
IMAGE = {
    'k1-venv': 'ubuntu:24.04',
    'k2-lint-error': 'ubuntu:24.04',
    'k3-base': 'ubuntu:22.04',
    'k4-managed': 'ubuntu:24.04',
    'k5-execute-only': 'cimg/python:3.14',
}
SUCCESS = ('k1-venv', 'k3-base', 'k5-execute-only')
FAILURES = ('k2-lint-error', 'k4-managed')
HERE = Path(__file__).resolve().parent
WORK = Path('/tmp/yamllint-route')
OUT = WORK / 'evidence'
A, B, HELPER = WORK / 'A', WORK / 'B', WORK / 'helper'
PIP = OUT / 'pip'
BASE = '/usr/bin/python3'
PRIMARY, OTHER = '1.38.0', '1.37.1'
ROUTE_OBSERVER = 'route-observer.py'
PIP_OBSERVER = 'k4-pip-observer.py'
TARGET = 'fixtures/keep.yml'
ERROR_FILE = 'fixtures/error.yml'
ERROR_BYTES = b'---\nmessage: lint error  \n'
ERROR = b'fixtures/error.yml:2:20: [error] trailing spaces (trailing-spaces)\n'
LIST = b'fixtures/keep.yml\nfixtures/sub/keep.yml\n'
REFUSAL = (
    'yamllint Orb: install: selected base Python is externally managed (EXTERNALLY-MANAGED); '
    'nothing installed; yamllint was not run'
)
CHECK = 'Check consumer evidence'
PREP = 'Identify the runtime and prepare fixtures'
START = 'Start launch observation'
NEXT = 'Select the caller PATH for the next execute'
CHECKOUT = 'verify-consumer-checkout'
DISPLAY = 'Show yamllint version'
BODY = 'Execute yamllint'
INSTALL = 'Install yamllint'
SCRIPT = 'python3 .circleci/verify-consumer-routes.py '
APT = (
    'apt-get update -qq\n'
    'DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends '
    'python3 python3-pip git ca-certificates openssh-client'
)
VENV_APT = 'DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-venv'
K4_BEGIN = '/usr/bin/python3 -I .circleci/k4-pip-observer.py begin ' + str(PIP)
K4_END = '/usr/bin/python3 -I .circleci/k4-pip-observer.py end ' + str(PIP)
UI_PREFIX = ['Spin up environment', 'Preparing environment variables']


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pins():
    return json.loads((HERE / 'compatibility-contract.json').read_text())['feature_suite_sha256']


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(name, command, always=False):
    action = {'name': name, 'command': command}
    if always:
        action['when'] = 'always'
    return {'run': action}


def selection(job):
    if job in ('k3-base', 'k4-managed'):
        return {'python_path': BASE}
    return {'venv_path': str(A)}


def install(job):
    args = {'version': PRIMARY, 'python_path': BASE}
    if job in ('k1-venv', 'k2-lint-error'):
        args['venv_path'] = str(A)
    return {'yamllint/install': args}


def pip_boundary(label):
    # Shell utilities record the install interval without starting an observed Python.
    log = str(PIP / 'events.jsonl')
    return f'if test -r {log}; then\n  wc -c < {log}\nelse\n  echo unavailable\nfi > {OUT}/pip-{label}.bytes'


def planned_steps(job):
    steps = []
    if IMAGE[job].startswith('ubuntu:'):
        steps.append(run('Prepare Ubuntu checkout tools and Python', APT))
    steps += ['checkout', CHECKOUT]
    if job in ('k1-venv', 'k2-lint-error'):
        steps.append(run('Install Ubuntu venv support', VENV_APT))
    script = SCRIPT if job == 'k5-execute-only' else SCRIPT.replace('python3 ', '/usr/bin/python3 ', 1)
    prep = script + 'prepare'
    if job == 'k4-managed':
        prep += (
            '\nrc=0\n'
            + K4_BEGIN
            + ' || rc=$?\nprintf "%s\\n" "$rc" > '
            + str(OUT / 'pip-begin.exit')
            + '\n'
            + pip_boundary('start')
        )
    steps.append(run(PREP, prep))
    if job != 'k5-execute-only':
        steps.append(install(job))
    if job != 'k4-managed':
        steps.append(run(START, script + 'observe'))
        args = selection(job)
        if job == 'k2-lint-error':
            steps.append(
                {
                    'yamllint/execute': {
                        **args,
                        'targets': ERROR_FILE,
                        'format': 'parsable',
                        'config_data': 'extends: default',
                        'output_file': str(OUT / 'lint.txt'),
                    }
                }
            )
        else:
            steps.extend(
                [
                    {'yamllint/execute': {**args, 'targets': TARGET}},
                    {
                        'yamllint/execute': {
                            **args,
                            'targets': 'fixtures',
                            'config_file': str(WORK / 'listing.yml'),
                            'list_files': True,
                            'output_file': str(OUT / 'primary.list'),
                        }
                    },
                ]
            )
            if job in ('k1-venv', 'k5-execute-only'):
                steps.extend([run(NEXT, script + 'next'), {'yamllint/execute': {'targets': TARGET}}])
    check = script + 'check'
    if job == 'k4-managed':
        # end must be the first Python process after the public install.
        check = pip_boundary('end') + '\nrc=0\n' + K4_END + ' || rc=$?\n' + check + ' --pip-exit "$rc"'
    steps += [
        run(CHECK, check, always=True),
        {'store_artifacts': {'path': str(OUT), 'destination': 'consumer-route'}},
    ]
    return steps


def job_definition(job, release):
    return {
        'environment': {
            'VERIFICATION_SCOPE': 'consumer',
            'VERIFICATION_IMAGE': IMAGE[job],
            'RELEASE_COMMIT': release,
        },
        'executor': (
            'yamllint/default' if job == 'k5-execute-only' else {'name': 'yamllint/default', 'image': IMAGE[job]}
        ),
        'steps': planned_steps(job),
    }


def ui_names(job):
    names = list(UI_PREFIX)
    for step in planned_steps(job):
        if step == CHECKOUT:
            names.append('Verify consumer checkout')
        elif step == 'checkout':
            names.append('Checkout code')
        elif 'run' in step:
            names.append(step['run']['name'])
        elif 'yamllint/execute' in step:
            names.extend([DISPLAY, BODY])
        elif 'yamllint/install' in step:
            names.append(INSTALL)
        else:
            names.append('Uploading artifacts')
    return names


def record_template(job):
    fail = INSTALL if job == 'k4-managed' else BODY
    return {
        'method': 'CircleCI UI',
        'job_name': job,
        'job_status': 'unconfirmed',
        'job_url': 'unconfirmed',
        'release_commit': 'unconfirmed',
        'consumer_commit': 'unconfirmed',
        'confirmed_by': 'unconfirmed',
        'confirmed_at': 'unconfirmed',
        'runtime': {key: 'unconfirmed' for key in ('image', 'os', 'python', 'target_python', 'yamllint')},
        'steps': [{'name': s, 'status': 'unconfirmed'} for s in ui_names(job)],
        'failed_step': {
            'name': fail,
            'preceded_by': ui_names(job)[ui_names(job).index(fail) - 1],
            'exit_code': 'unconfirmed',
            'output': 'unconfirmed',
        },
        'in_job_check': {'step': CHECK, 'status': 'unconfirmed'},
        'artifact': {'path': 'consumer-route', 'retrieved_how': 'unconfirmed'},
    }

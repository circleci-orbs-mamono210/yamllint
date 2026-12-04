#!/usr/bin/env python3
"""Consumer-side preparation and evidence collection around unmodified registry Orb steps."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys

import consumer_routes as c
import consumer_evidence as evidence


def module(name):
    spec = importlib.util.spec_from_file_location(name[:-3], c.HERE / name)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def save(name, data):
    (c.OUT / name).write_text(json.dumps(data, indent=2) + '\n')


def capture(*args):
    return subprocess.check_output([str(a) for a in args], text=True).strip()


def target(job):
    return Path(c.BASE) if job in ('k3-base', 'k4-managed') else c.A / 'bin/python'


def k4_control(label):
    (c.OUT / 'window').write_text(label)
    for exe, expected in (([c.BASE, '-I', '-m', 'yamllint'], 1), ([str(c.WORK / 'path-bin/yamllint')], 0)):
        result = subprocess.run([*exe, '--version'], capture_output=True, text=True)
        if expected:
            c.require(
                result.returncode == 1 and 'No module named yamllint' in result.stderr,
                'Managed base control changed',
            )
        else:
            c.require(
                result.returncode == 0 and result.stdout.strip() == 'yamllint ' + c.OTHER, 'PATH control changed'
            )


def prepare(job, route):
    checkout = module('prepare-consumer.py').verify_checkout()
    c.WORK.mkdir()
    c.OUT.mkdir()
    (c.OUT / 'observers').mkdir()
    for name in [c.ROUTE_OBSERVER] + ([c.PIP_OBSERVER] if job == 'k4-managed' else []):
        path = c.HERE / name
        c.require(c.sha(path.read_bytes()) == c.pins()[name], 'Observer hash mismatch: ' + name)
        shutil.copyfile(path, c.OUT / 'observers' / name)
    before = route.base_state()
    version = platform.python_version()
    os_name = platform.freedesktop_os_release()['PRETTY_NAME']
    identity = dict(
        **checkout,
        job=job,
        job_url=os.environ['CIRCLE_BUILD_URL'],
        build=os.environ['CIRCLE_BUILD_NUM'],
        workflow=os.environ['CIRCLE_WORKFLOW_ID'],
        image=os.environ['VERIFICATION_IMAGE'],
        os=os_name,
        python=version,
        architecture=platform.machine(),
        uid=os.geteuid(),
        target_python=str(target(job)),
        requested_version=c.PRIMARY,
    )
    save('identity.json', identity)
    save('base-before.json', before)
    evidence.runtime(identity, job)
    print(json.dumps(identity, sort_keys=True), flush=True)
    c.require(not c.A.exists(), 'Primary venv already exists')
    route.fixture_venv(c.B, c.OTHER)
    if job == 'k5-execute-only':
        route.fixture_venv(c.A, c.PRIMARY)
    tools = c.WORK / 'path-bin'
    tools.mkdir()
    cli = tools / 'yamllint'
    cli.write_text(f'#!/bin/sh\nexport ROUTE_PATH_CLI=1\nexec {c.B}/bin/python -I -m yamllint "$@"\n')
    cli.chmod(0o755)
    if job == 'k1-venv':
        subprocess.run([c.BASE, '-I', '-m', 'venv', '--without-pip', c.HELPER], check=True)
        shim = tools / 'python3'
        shim.write_text(f'#!/bin/sh\nexec {c.HELPER}/bin/python3 "$@"\n')
        shim.chmod(0o755)
    with Path(os.environ['BASH_ENV']).open('a') as f:
        f.write('\nexport PATH=' + shlex.quote(str(tools) + ':' + os.environ['PATH']) + '\n')
    (c.OUT / 'launches.jsonl').touch(exist_ok=False)
    if job == 'k4-managed':
        (c.OUT / 'results').mkdir()
        for exe in [c.BASE, c.B / 'bin/python']:
            route.hook(exe)
        k4_control('before-control')
        (c.OUT / 'window').write_text('install')
        return
    fixtures = Path('fixtures')
    fixtures.mkdir()
    (fixtures / 'sub').mkdir()
    for name in (*route.LISTED, 'fixtures/drop.yml'):
        Path(name).write_text('---\nkey: value\n')
    if job == 'k2-lint-error':
        Path(c.ERROR_FILE).write_bytes(c.ERROR_BYTES)
    (c.WORK / 'listing.yml').write_text(route.CONFIG)
    c.require(
        capture(cli, '--config-file', c.WORK / 'listing.yml', '--list-files', '--', 'fixtures') == '',
        'The PATH version does not distinguish the listing fixture',
    )


def observe(job, route):
    selected = target(job)
    query = (
        'import json,sys,yamllint; print(json.dumps(dict(executable=sys.executable, prefix=sys.prefix, '
        'base_prefix=sys.base_prefix, origin=yamllint.__file__, version=yamllint.__version__)))'
    )
    primary = json.loads(capture(selected, '-I', '-c', query))
    save('primary.json', primary)
    helper = json.loads(
        capture(
            'python3',
            '-I',
            '-c',
            'import json,sys,os,select,stat; '
            'print(json.dumps(dict(executable=sys.executable, prefix=sys.prefix, '
            'origins={m.__name__:m.__spec__.origin for m in (os,select,stat,sys)})))',
        )
    )
    save('helper.json', helper)
    # Install one copy per interpreter site. In K3 the selected base also runs the helper.
    for exe in dict.fromkeys(map(str, [selected, c.B / 'bin/python', helper['executable']])):
        route.hook(exe)
    save('base-after.json', route.base_state())
    (c.OUT / 'window').write_text('selected')


def check(job, route, pip_exit):
    try:
        if job == 'k4-managed':
            c.require((c.OUT / 'window').read_text() == 'install', 'Missing install window')
            k4_control('after-control')
            save('base-after.json', route.base_state())
            save('result-files.json', sorted(p.name for p in (c.OUT / 'results').iterdir()))
            save(
                'pip-collection.json',
                dict(
                    begin_exit=int((c.OUT / 'pip-begin.exit').read_text()),
                    exit=pip_exit,
                    result_present=(c.PIP / 'result.json').is_file(),
                ),
            )
        (c.OUT / 'window').unlink()
        verdict = evidence.routes(c.OUT, job)
        save(
            'check.json',
            dict(result='PASS', identity=evidence.read(c.OUT / 'identity.json'), observations=verdict),
        )
        print(json.dumps(verdict, sort_keys=True))
    except Exception as error:
        save('check.json', dict(result='FAIL', error=str(error)))
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'observe', 'next', 'check'))
    parser.add_argument('--pip-exit', type=int)
    args = parser.parse_args()
    job = os.environ['CIRCLE_JOB']
    c.require(job in c.IMAGE, 'Unknown consumer job')
    os.environ.update(ROUTE_JOB=job, ROUTE_IMAGE=c.IMAGE[job])
    route = module('route-evidence.py')
    if args.action == 'prepare':
        prepare(job, route)
    elif args.action == 'observe':
        observe(job, route)
    elif args.action == 'next':
        c.require(
            job in ('k1-venv', 'k5-execute-only') and (c.OUT / 'window').read_text() == 'selected',
            'Unexpected PATH transition',
        )
        (c.OUT / 'window').write_text('path')
    else:
        check(job, route, args.pip_exit)


if __name__ == '__main__':
    try:
        main()
    except (OSError, KeyError, RuntimeError, ValueError, AssertionError, subprocess.SubprocessError) as error:
        sys.exit(str(error))

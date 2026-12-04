#!/usr/bin/env python3
"""Judge one published-consumer job from the UI and its downloaded artifacts."""

import argparse
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import re
import sys

import consumer_evidence as e
import consumer_routes as c

require = c.require


def load(name):
    spec = importlib.util.spec_from_file_location(name, c.HERE / (name + '.py'))
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def k0(root, job, release, commit, url):
    folder = (
        'minimal'
        if job == 'minimal'
        else ('boolean-runtime' if job.startswith('boolean-') else 'output-file-runtime')
    )
    folder = root / folder
    doc = e.read(folder / ('minimal.json' if job == 'minimal' else 'results.json'))
    i = doc['identity']
    ci = i['ci']
    require(
        doc['result'] == 'PASS'
        and i['kind'] == 'CircleCI'
        and i['scope'] == 'consumer'
        and i['configured_image_executed'] is True
        and i['tracked_dirty'] is False
        and i['configured_orb'] == c.ORB
        and i['configured_image'] == 'cimg/python:3.14'
        and re.fullmatch(r'3\.14\.\d+', i['python'])
        and i['release_commit'] == release
        and i['checkout_commit'] == ci['CIRCLE_SHA1'] == commit
        and ci['CIRCLE_BRANCH'] == c.BRANCH
        and ci['CIRCLE_JOB'] == job,
        'K0 job or revision mismatch',
    )
    for link in (url, ci['CIRCLE_BUILD_URL']):
        e.ci_link(link, ci['CIRCLE_BUILD_NUM'], ci['CIRCLE_WORKFLOW_ID'])
    version = i['packages']['yamllint']
    if job == 'minimal':
        require(
            isinstance(version, str)
            and re.fullmatch(r'\d+(?:\.\d+)+[a-z0-9.+-]*', version)
            and doc['scope'] == 'Preceding checkout/install/execute with omitted parameters succeeded',
            'Missing minimal evidence',
        )
        return {'minimal': version}
    require(job.endswith('-' + version) and version in (c.PRIMARY, c.OTHER), 'K0 installed version mismatch')
    if job.startswith('boolean-'):
        b = load('verify-boolean-parameters')
        control = doc['configuration_control']
        require(
            control['status'] == 1
            and control['stderr'] == ''
            and '[error]' in control['stdout']
            and '(line-length)' in control['stdout'],
            'Missing upstream configuration control',
        )
        require([x['case'] for x in doc['results']] == list(b.CASES), 'Missing or reordered boolean results')
        for r in doc['results']:
            require(set(r['raw_parameters']) == set(b.PARAMETERS), 'Missing boolean launch parameters')
            b.validate_raw(r['case'], r['raw_parameters'])
            b.validate(r['case'], r['argv'], r['status'], r['stdout'], r['stderr'])
        return {'boolean': len(b.CASES)}
    o = load('verify-output-file')
    require([x['case'] for x in doc['cases']] == list(o.CASES), 'Missing or reordered output_file results')
    defaults = o.defaults()
    for r in doc['cases']:
        case = r['case']
        values = o.typed(case, str(o.ABSOLUTE))
        _, argv, kind = o.CASES[case]
        saving = bool(values.get('output_file'))
        require(
            r['typed_parameters'] == values
            and r['argv'] == argv
            and r['body_status'] == 0
            and r['saving'] is saving
            and r['orb_step'] == 'succeeded: the following on_success step ran',
            'Output case mismatch: ' + case,
        )
        require(set(r['raw_parameters']) == set(o.PARAMETERS.values()), 'Missing raw parameters: ' + case)
        o.validate_raw(case, values, defaults, r['raw_parameters'])
        step = {'stdout': r['step_stdout'], 'stderr': r['step_stderr']}
        require(step in r['observed_steps'], 'Missing observed step: ' + case)
        o.check_connections(case, saving, step, {'stdout': r['body_stdout'], 'stderr': r['body_stderr']})
        raw = e.data(folder / 'reference' / (case + '.out'))
        o.check_meaning(case, kind, raw)
        require(
            r['reference'] == dict(status=0, stdout_bytes=len(raw), stdout_sha256=c.sha(raw), stderr_bytes=0),
            'Reference output or status changed: ' + case,
        )
        saved = folder / 'saved' / (case + '.out')
        if saving:
            require(
                e.data(saved) == raw
                and r['saved']
                == dict(
                    output_file=values['output_file'],
                    bytes=len(raw),
                    sha256=c.sha(raw),
                    equals_reference_stdout=True,
                ),
                'Saved output differs: ' + case,
            )
        else:
            require('saved' not in r and not saved.exists(), 'Unexpected saved output: ' + case)
    return {'output_file': len(o.CASES)}


def known(value):
    return isinstance(value, str) and bool(value.strip()) and value.strip().lower() != 'unconfirmed'


def failure_ui(record, job, i):
    template = c.record_template(job)
    d08 = load('verify-consumer-d08')
    require(
        all(not d08.SECRET.search(text) for _, text in d08.strings(record)),
        'UI record includes credential or output URL',
    )
    require(
        record['method'] == 'CircleCI UI'
        and record['job_name'] == job
        and record['job_status'] == 'failed'
        and record['release_commit'] == i['release_commit']
        and record['consumer_commit'] == i['consumer_commit']
        and known(record['confirmed_by'])
        and known(record['confirmed_at'])
        and datetime.fromisoformat(record['confirmed_at'].replace('Z', '+00:00')).utcoffset() is not None,
        'UI verification identity or time is incomplete',
    )
    e.ci_link(record['job_url'], i['build'], i['workflow'])
    require(
        record['runtime']
        == dict(
            image=i['image'], os=i['os'], python=i['python'], target_python=i['target_python'], yamllint=c.PRIMARY
        ),
        'UI target version or runtime does not match the artifact',
    )
    failed = template['failed_step']
    require(
        record['steps']
        == [dict(name=s, status='failed' if s == failed['name'] else 'success') for s in c.ui_names(job)],
        'Missing, failed, skipped or reordered UI step',
    )
    code, reason = (2, c.REFUSAL) if job == e.K4 else (1, c.ERROR.decode().rstrip('\n'))
    f = record['failed_step']
    require(
        f['name'] == failed['name']
        and f['preceded_by'] == failed['preceded_by']
        and type(f['exit_code']) is int
        and f['exit_code'] == code
        and f['output'] == reason,
        'Wrong failed step, exit code or diagnostic',
    )
    require(
        record['in_job_check'] == dict(step=c.CHECK, status='success')
        and record['artifact']['path'] == 'consumer-route'
        and known(record['artifact']['retrieved_how']),
        'UI does not confirm the always-run check and artifact retrieval',
    )


def judge(job, status, url, release, commit, root, record=None, rc=None):
    require(e.revision(release) and e.revision(commit) and release != commit, 'Supply two distinct full SHAs')
    failure = job in (*c.FAILURES, 'd08-failed-lint-artifact')
    require(status == ('failed' if failure else 'success'), 'Unexpected CircleCI job status')
    if job == 'd08-failed-lint-artifact':
        require(
            record is not None
            and record['job_url'] == url
            and record['release_commit'] == release
            and record['consumer_commit'] == commit,
            'D08 record is from another build',
        )
        d08 = load('verify-consumer-d08')
        confirm = e.read(root / 'yamllint-d08-evidence' / d08.CHECK_EVIDENCE)
        e.ci_link(url, confirm['ci']['CIRCLE_BUILD_NUM'], confirm['ci'].get('CIRCLE_WORKFLOW_ID'))
        verdict, reasons = d08.judge(record, e.data(root / d08.ARTIFACT), confirm)
        require(verdict == 'PASS', ', '.join(reasons))
        return {'D08': 'PASS'}
    if job not in c.IMAGE:
        return k0(root, job, release, commit, url)
    directory = root / 'consumer-route'
    i = e.read(directory / 'identity.json')
    require(i['release_commit'] == release and i['consumer_commit'] == commit, 'Evidence is from another revision')
    e.ci_link(url, i['build'], i['workflow'])
    result = e.routes(directory, job)
    check = e.read(directory / 'check.json')
    require(
        check == dict(result='PASS', identity=i, observations=result),
        'Always-run result differs from retrieved artifacts',
    )
    if failure:
        require(record is not None, 'Missing UI record')
        failure_ui(record, job, i)
    if job == e.K4 and result['pip'] == 'unconfirmed' and rc is not None:
        result['rc_job_url'] = e.rc_support(rc, release, url)
        result['pip'] = 'supported by final RC'
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--job', required=True, choices=list(load('prepare-consumer').EXPANDED_JOBS))
    ap.add_argument('--job-status', required=True, choices=['success', 'failed'])
    ap.add_argument('--job-url', required=True)
    ap.add_argument('--release', required=True)
    ap.add_argument('--consumer', required=True)
    ap.add_argument(
        '--artifacts', required=True, type=Path, help='Directory containing the job artifact destinations'
    )
    ap.add_argument('--record', type=Path, help='Completed UI form for this expected failure')
    ap.add_argument(
        '--rc-artifacts', type=Path, help='Independent final RC route-e04-r2/route-verification directory'
    )
    args = ap.parse_args()
    result = judge(
        args.job,
        args.job_status,
        args.job_url,
        args.release,
        args.consumer,
        args.artifacts,
        e.read(args.record) if args.record else None,
        args.rc_artifacts,
    )
    verdict = 'UNCONFIRMED' if result.get('pip') == 'unconfirmed' else 'PASS'
    print(json.dumps(dict(job=args.job, verdict=verdict, evidence=result), indent=2))
    return int(verdict != 'PASS')


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, KeyError, IndexError, TypeError, ValueError, RuntimeError, AssertionError) as error:
        print(json.dumps(dict(verdict='FAIL', reason=str(error))))
        sys.exit(1)

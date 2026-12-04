#!/usr/bin/env python3
"""#5570 pre-publication positive and fault controls. All build identities in these records are synthetic."""

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import consumer_evidence as ev
import consumer_routes as c
from importlib.util import module_from_spec, spec_from_file_location

spec = spec_from_file_location('judge_consumer', c.HERE / 'judge-consumer.py')
judge = module_from_spec(spec)
spec.loader.exec_module(judge)

RELEASE, COMMIT = 'a1' * 20, 'c2' * 20
URL = f'https://circleci.com/gh/{c.OWNER}/{c.REPO}/123'
FLOW = 'd185cc7e-63eb-49a9-ae0c-84bc8f50c47e'
BASE = dict(
    executable=c.BASE,
    prefix='/usr',
    base_prefix='/usr',
    marker='/usr/lib/python3.12/EXTERNALLY-MANAGED',
    marker_sha256='a' * 64,
    packages_sha256='b' * 64,
    yamllint=None,
)
ORIGINS = dict(os='frozen', stat='frozen', sys='built-in', select='built-in')
K4 = ev.K4
K2 = 'k2-lint-error'


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) + '\n')


def log(path, events):
    path.write_bytes(b''.join((json.dumps(e) + '\n').encode() for e in events))


def identity(job):
    prefix = c.IMAGE[job]
    os_version, python = (
        ('Ubuntu 22.04.5 LTS', '3.10.12') if prefix.endswith('22.04') else ('Ubuntu 24.04.5 LTS', '3.12.3')
    )
    if job == 'k5-execute-only':
        python = '3.14.0'
    return dict(
        job=job,
        configured_orb=c.ORB,
        branch=c.BRANCH,
        release_commit=RELEASE,
        consumer_commit=COMMIT,
        job_url=URL,
        workflow=FLOW,
        build='123',
        image=prefix,
        os=os_version,
        python=python,
        architecture='x86_64',
        uid=0,
        requested_version=c.PRIMARY,
        target_python=c.BASE if job in (K4, 'k3-base') else str(c.A / 'bin/python'),
    )


def cli(exe, prefix, version, step, args, window='selected', path=False):
    return dict(
        action='yamllint',
        window=window,
        isolated=1,
        step=step,
        args=args,
        prefix=prefix,
        base_prefix='/usr',
        executable=exe,
        version=version,
        via_path=path,
        origin=(prefix + '/lib/yamllint/__init__.py') if version else None,
    )


def pip_example(directory):
    p = directory / 'pip'
    p.mkdir()
    observer = c.sha((c.HERE / c.PIP_OBSERVER).read_bytes())
    shutil.copyfile(c.HERE / c.PIP_OBSERVER, p / 'hook.py')
    opening, closing = [[dict(python=c.BASE, pid=n, valid=True)] for n in (10, 13)]

    def event(pid, kind, op=''):
        return dict(pid=pid, python=c.BASE, event=kind, operation=op)

    window = [event(11, 'start'), event(11, 'command', 'inspect-r1')]
    log(p / 'events.jsonl', ev.control_events(opening))
    prefix = (p / 'events.jsonl').read_bytes()
    (directory / 'pip-start.bytes').write_text(str(len(prefix)))
    log(p / 'events.jsonl', ev.control_events(opening) + window)
    (directory / 'pip-end.bytes').write_text(str((p / 'events.jsonl').stat().st_size))
    put(
        p / 'begin.json',
        dict(offset=len(prefix), prefix_sha256=c.sha(prefix), controls=opening, observer=[0, 0, 0, observer]),
    )
    log(
        p / 'events.jsonl', ev.control_events(opening) + window + [event(12, 'start')] + ev.control_events(closing)
    )
    put(
        p / 'result.json',
        dict(
            observer_sha256=observer,
            coverage_valid=True,
            status='zero',
            pip_count=0,
            observed_pip=[],
            window=window,
            opening_controls=opening,
            closing_controls=closing,
        ),
    )
    put(directory / 'pip-collection.json', dict(begin_exit=0, exit=0, result_present=True))


def route_example(root, job):
    directory = root / 'consumer-route'
    directory.mkdir()
    i = identity(job)
    put(directory / 'identity.json', i)
    observers = directory / 'observers'
    observers.mkdir()
    shutil.copy(c.HERE / c.ROUTE_OBSERVER, observers)
    before = BASE.copy()
    after = before.copy()
    target = i['target_python']
    prefix = '/usr' if target == c.BASE else str(c.A)
    if job == K4:
        shutil.copy(c.HERE / c.PIP_OBSERVER, observers)
        put(directory / 'result-files.json', [])
        events = []
        for window in ('before-control', 'after-control'):
            events += [
                cli(c.BASE, '/usr', None, 'display', ['--version'], window),
                cli(str(c.B / 'bin/python'), str(c.B), c.OTHER, 'display', ['--version'], window, True),
            ]
        pip_example(directory)
    else:
        helper = dict(
            executable=str(c.HELPER / 'bin/python3') if job == 'k1-venv' else c.BASE,
            prefix=str(c.HELPER) if job == 'k1-venv' else '/usr',
            origins=ORIGINS.copy(),
        )
        put(directory / 'helper.json', helper)

        def selected(step, args):
            return cli(target, prefix, c.PRIMARY, step, args)

        version = [selected('display', ['--version']), selected('body', ['--version'])]

        def helper_call(action):
            return dict(action=action, **helper, isolated=1, window='selected')

        if job == K2:
            args = ['--config-data', 'extends: default', '--format', 'parsable', '--', c.ERROR_FILE]
            (directory / 'lint.txt').write_bytes(c.ERROR)
            events = []
        else:
            args = ['--config-file', str(c.WORK / 'listing.yml'), '--list-files', '--', 'fixtures']
            (directory / 'primary.list').write_bytes(c.LIST)
            events = [*copy.deepcopy(version), selected('body', ['--', c.TARGET])]
        events.extend(
            [
                *version,
                helper_call('prepare'),
                selected('body', args),
                helper_call('forward'),
                helper_call('finalize'),
            ]
        )
        if job in ('k1-venv', 'k5-execute-only'):
            for phase, args in [('display', ['--version']), ('body', ['--', c.TARGET])]:
                events.append(cli(str(c.B / 'bin/python'), str(c.B), c.OTHER, phase, args, 'path', True))
        origin = version[0]['origin']
        put(
            directory / 'primary.json',
            dict(executable=target, prefix=prefix, base_prefix='/usr', version=c.PRIMARY, origin=origin),
        )
        if job == 'k3-base':
            before['marker_sha256'] = after['marker_sha256'] = None
            after['yamllint'] = origin
    put(directory / 'base-before.json', before)
    put(directory / 'base-after.json', after)
    for n, row in enumerate(events, 30):
        row['pid'] = n
    log(directory / 'launches.jsonl', events)
    put(directory / 'check.json', dict(result='PASS', identity=i, observations=ev.routes(directory, job)))
    return directory


def completed(job):
    i = identity(job)
    record = c.record_template(job)
    record.update(
        job_status='failed',
        job_url=URL,
        confirmed_by='fixture',
        confirmed_at='2026-12-04T12:00:00+09:00',
        release_commit=RELEASE,
        consumer_commit=COMMIT,
    )
    record['runtime'] = {k: i[k] for k in ('image', 'os', 'python', 'target_python')}
    record['runtime']['yamllint'] = c.PRIMARY
    f = record['failed_step']
    f.update(exit_code=2 if job == K4 else 1, output=c.REFUSAL if job == K4 else c.ERROR.decode().rstrip('\n'))
    for step in record['steps']:
        step['status'] = 'failed' if step['name'] == f['name'] else 'success'
    record['in_job_check']['status'] = 'success'
    record['artifact']['retrieved_how'] = 'Downloaded from the job Artifacts tab'
    return record


def rc_example(directory, consumer):
    release_base = BASE.copy()
    ci = dict(
        CIRCLE_JOB='route-e04-r2',
        CIRCLE_BUILD_URL=URL[:-3] + '120',
        CIRCLE_BUILD_NUM='120',
        CIRCLE_WORKFLOW_ID=FLOW,
    )
    i = dict(
        commit=RELEASE,
        job='route-e04-r2',
        configured_image='ubuntu:24.04',
        os='Ubuntu 24.04.5 LTS',
        python='3.12.3',
        ci=ci,
        base=release_base,
    )
    put(directory / 'identity.json', i)
    p = c.pins()
    names = (c.ROUTE_OBSERVER, c.PIP_OBSERVER)
    shutil.copytree(consumer / 'observers', directory / 'observer-files')
    suites = {'test-k4-window.py': 5, 'test-route-faults.py': 4}
    put(
        directory / 'l1-results.json',
        dict(
            identity=i,
            passed=True,
            observer_sha256={n: p[n] for n in names},
            assigned=suites,
            results={
                n: dict(expected=count, actual=count, exit=0, sha256=p[n], passed=True)
                for n, count in suites.items()
            },
        ),
    )
    measured = ev.read(consumer / 'pip/result.json')
    put(directory / 'k4/correct/result.json', measured)
    snapshot = dict(
        python=c.BASE,
        prefix='/usr',
        base_prefix='/usr',
        marker=BASE['marker'],
        marker_sha256=BASE['marker_sha256'],
        yamllint_found=False,
    )
    put(
        directory / 'k4/correct/install.json',
        dict(
            before=snapshot,
            after=snapshot,
            decoy_calls=0,
            exit=2,
            off_exit=2,
            stderr=c.REFUSAL + '\n',
            off_stderr=c.REFUSAL + '\n',
            stdout='',
            off_stdout='',
        ),
    )
    for name in ('version', 'install'):
        put(
            directory / ('k4/' + name + '/result.json'),
            dict(observer_sha256=p[c.PIP_OBSERVER], status='pip-started', observed_pip=[dict(operation=name)]),
        )
    put(directory / 'k4/paused/result.json', dict(status='unconfirmed', coverage_valid=False))


def k0_example(root, job, version):
    ci = dict(
        CIRCLE_JOB=job,
        CIRCLE_BRANCH=c.BRANCH,
        CIRCLE_SHA1=COMMIT,
        CIRCLE_BUILD_NUM='123',
        CIRCLE_BUILD_URL=URL,
        CIRCLE_WORKFLOW_ID=FLOW,
    )
    i = dict(
        release_commit=RELEASE,
        checkout_commit=COMMIT,
        kind='CircleCI',
        scope='consumer',
        configured_orb=c.ORB,
        configured_image='cimg/python:3.14',
        configured_image_executed=True,
        python='3.14.0',
        tracked_dirty=False,
        ci=ci,
        packages={'yamllint': version},
    )
    doc = dict(identity=i, result='PASS')
    if job == 'minimal':
        path = root / 'minimal/minimal.json'
        doc['scope'] = 'Preceding checkout/install/execute with omitted parameters succeeded'
    elif job.startswith('boolean-'):
        b = judge.load('verify-boolean-parameters')
        doc.update(
            configuration_control=dict(
                status=1, stderr='', stdout='consumer-fixtures/long.yml:2:81: [error] long (line-length)\n'
            ),
            results=[],
        )
        content = dict(
            empty='',
            warning='consumer-fixtures/warning.yml:2:31: [warning] long (line-length)\n',
            error='consumer-fixtures/error.yml:2:20: [error] spaces (trailing-spaces)\n',
            listing='consumer-fixtures/listing/keep.yml\nconsumer-fixtures/listing/broken.yml\n',
        )
        for case, (argv, status, kind) in b.CASES.items():
            raw = {n: None for n in b.PARAMETERS}
            for n, flag in [
                ('PARAM_STRICT', '--strict'),
                ('PARAM_NO_WARNINGS', '--no-warnings'),
                ('PARAM_LIST_FILES', '--list-files'),
            ]:
                raw[n] = 'true' if flag in argv else 'false'
            doc['results'].append(
                dict(
                    case=case,
                    argv=argv,
                    status=status,
                    stderr='',
                    stdout=content.get(kind, content['listing']),
                    raw_parameters=raw,
                )
            )
        path = root / 'boolean-runtime/results.json'
    else:
        o = judge.load('verify-output-file')
        path = root / 'output-file-runtime/results.json'
        path.parent.mkdir()
        (path.parent / 'reference').mkdir()
        (path.parent / 'saved').mkdir()
        doc['cases'] = []
        diag = ':2:31: [warning] line too long (91 > 30 characters) (line-length)\n'
        texts = dict(
            empty='',
            warning=o.WARNING + diag,
            listing='output-fixtures/listing/keep.yml\noutput-fixtures/listing/sub/also.yaml\n',
            standard=o.WARNING + '\n  2:31  warning  line too long (91 > 30 characters)  (line-length)\n\n',
            colored='\x1b[4m' + o.WARNING + '\x1b[0m\n  2:31 \x1b[33mwarning\x1b[0m line too long (line-length)\n',
            long=''.join((target + diag) * count for target, count in zip(o.LONG_TARGETS, [1, 1, o.MANY])),
        )
        for case, (_, argv, kind) in o.CASES.items():
            vals = o.typed(case, str(o.ABSOLUTE))
            raw = {
                o.PARAMETERS[k]: str(vals.get(k, v)).lower() if k in o.BOOLEANS else vals.get(k, v)
                for k, v in o.defaults().items()
            }
            saving = bool(vals.get('output_file'))
            content = texts[kind].encode()
            step = dict(stdout=dict(identity=[1], isatty=False), stderr=dict(identity=[2], isatty=False))
            r = dict(
                case=case,
                typed_parameters=vals,
                raw_parameters=raw,
                argv=argv,
                body_status=0,
                saving=saving,
                orb_step='succeeded: the following on_success step ran',
                step_stdout=step['stdout'],
                step_stderr=step['stderr'],
                body_stdout=dict(identity=[3 if saving else 1], isatty=False),
                body_stderr=step['stderr'],
                observed_steps=[step],
                reference=dict(status=0, stdout_bytes=len(content), stdout_sha256=c.sha(content), stderr_bytes=0),
            )
            (path.parent / 'reference' / (case + '.out')).write_bytes(content)
            if saving:
                (path.parent / 'saved' / (case + '.out')).write_bytes(content)
                r['saved'] = dict(
                    output_file=vals['output_file'],
                    bytes=len(content),
                    sha256=c.sha(content),
                    equals_reference_stdout=True,
                )
            doc['cases'].append(r)
    put(path, doc)
    return path


class Controls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def decide(self, job, record=None, rc=None):
        return judge.judge(
            job, 'failed' if job in c.FAILURES else 'success', URL, RELEASE, COMMIT, self.root, record, rc
        )

    def test_minimal(self):
        p = k0_example(self.root, 'minimal', c.PRIMARY)
        self.assertEqual(self.decide('minimal'), {'minimal': c.PRIMARY})
        p.unlink()
        with self.assertRaises(ValueError):
            self.decide('minimal')

    def boolean_case(self, version):
        job = 'boolean-acceptance-' + version
        p = k0_example(self.root, job, version)
        self.assertEqual(self.decide(job), {'boolean': 10})
        doc = ev.read(p)
        for field in ('argv', 'stdout', 'raw_parameters'):
            damaged = copy.deepcopy(doc)
            del damaged['results'][0][field]
            put(p, damaged)
            with self.subTest(field=field), self.assertRaises((KeyError, ValueError)):
                self.decide(job)
        put(p, {**doc, 'results': doc['results'][:-1]})
        with self.assertRaises(ValueError):
            self.decide(job)

    def test_boolean_137(self):
        self.boolean_case(c.OTHER)

    def test_boolean_138(self):
        self.boolean_case(c.PRIMARY)

    def output_case(self, version):
        job = 'output-file-acceptance-' + version
        p = k0_example(self.root, job, version)
        self.assertEqual(self.decide(job), {'output_file': 10})
        doc = ev.read(p)
        for key in ('saved', 'reference'):
            artifact = p.parent / key / 'absolute-parsable.out'
            original = artifact.read_bytes()
            artifact.unlink()
            with self.subTest(missing=key), self.assertRaises(ValueError):
                self.decide(job)
            artifact.write_bytes(original)
        del doc['cases'][0]['raw_parameters']
        put(p, doc)
        with self.assertRaises(KeyError):
            self.decide(job)

    def test_output_137(self):
        self.output_case(c.OTHER)

    def test_output_138(self):
        self.output_case(c.PRIMARY)

    def success_route(self, job):
        d = route_example(self.root, job)
        result = self.decide(job)
        for artifact in (
            'launches.jsonl',
            'primary.list',
            'primary.json',
            'helper.json',
            'check.json',
            'observers/' + c.ROUTE_OBSERVER,
        ):
            p = d / artifact
            before = p.read_bytes()
            p.unlink()
            with self.subTest(artifact=artifact), self.assertRaises(ValueError):
                self.decide(job)
            p.write_bytes(before)
        return d, result

    def test_k1_selected_and_independent_helper(self):
        d, result = self.success_route('k1-venv')
        self.assertEqual(result, {'R2': 'PASS', 'R0e': 'PASS'})
        h = ev.read(d / 'helper.json')
        put(d / 'helper.json', {**h, 'prefix': str(c.A)})
        with self.assertRaisesRegex(ValueError, 'independent PATH'):
            self.decide('k1-venv')

    def test_k3_unmanaged_base(self):
        d, result = self.success_route('k3-base')
        self.assertEqual(result, {'R1': 'PASS'})
        put(d / 'base-before.json', BASE)
        with self.assertRaisesRegex(ValueError, 'unmanaged base'):
            self.decide('k3-base')

    def test_k5_requires_both_components(self):
        job = 'k5-execute-only'
        d, result = self.success_route(job)
        self.assertEqual(result, {'R3': 'PASS', 'R0e': 'PASS'})
        p = d / 'launches.jsonl'
        events = ev.rows(p.read_bytes())
        for label in ('selected', 'path'):
            log(p, [e for e in events if e['window'] != label])
            with self.subTest(missing=label), self.assertRaises(ValueError):
                self.decide(job)
            changed = copy.deepcopy(events)
            next(r for r in changed if r['window'] == label)['version'] = '1.0'
            log(p, changed)
            with self.subTest(version=label), self.assertRaises(ValueError):
                self.decide(job)

    def failure(self, job):
        d = route_example(self.root, job)
        r = completed(job)
        blank = ev.read(c.HERE / 'consumer' / (job + '-record.template.json'))
        self.assertEqual(blank, c.record_template(job))
        self.decide(job, r)
        with self.assertRaises((KeyError, ValueError)):
            self.decide(job, blank)
        for key in ('yamllint', 'python', 'image'):
            for val in (None, 'wrong'):
                x = copy.deepcopy(r)
                if val is None:
                    del x['runtime'][key]
                else:
                    x['runtime'][key] = val
                with self.subTest(job=job, key=key, val=val), self.assertRaises(ValueError):
                    self.decide(job, x)
        for key, val in [('name', 'other'), ('exit_code', 0), ('exit_code', True), ('output', 'unrelated')]:
            x = copy.deepcopy(r)
            x['failed_step'][key] = val
            with self.subTest(job=job, key=key), self.assertRaises(ValueError):
                self.decide(job, x)
        for status in ('skipped', 'failed'):
            x = copy.deepcopy(r)
            x['steps'][-2]['status'] = status
            with self.assertRaises(ValueError):
                self.decide(job, x)
        for key in ('check.json', 'base-before.json', 'observers/' + c.ROUTE_OBSERVER):
            p = d / key
            raw = p.read_bytes()
            p.unlink()
            with self.assertRaises(ValueError):
                self.decide(job, r)
            p.write_bytes(raw)
        return d, r

    def test_k2_requires_ui_and_exact_body_version(self):
        d, r = self.failure(K2)
        p = d / 'launches.jsonl'
        rows = ev.rows(p.read_bytes())
        for missing in (True, False):
            altered = copy.deepcopy(rows)
            body = next(x for x in altered if x.get('args', [])[-1:] == [c.ERROR_FILE])
            if missing:
                del body['version']
            else:
                body['version'] = c.OTHER
            log(p, altered)
            with self.subTest(missing=missing), self.assertRaises((KeyError, ValueError)):
                self.decide(K2, r)
        log(p, rows)
        (d / 'lint.txt').write_bytes(b'')
        with self.assertRaisesRegex(ValueError, 'diagnostic'):
            self.decide(K2, r)

    def test_k4_direct_requires_covered_window(self):
        d, r = self.failure(K4)
        self.assertEqual(self.decide(K4, r)['pip'], 'direct')
        path = d / 'pip/events.jsonl'
        original = path.read_bytes()
        path.write_bytes(b'')
        self.assertEqual(ev.routes(d, K4)['pip'], 'unconfirmed')
        path.write_bytes(original)
        p = d / 'pip/result.json'
        result = ev.read(p)
        for change in ({'coverage_valid': False}, {'window': []}, {'observer_sha256': '0' * 64}):
            put(p, {**result, **change})
            with self.subTest(change=change):
                self.assertNotEqual(ev.routes(d, K4)['pip'], 'direct')
        put(p, {**result, 'closing_controls': []})
        self.assertEqual(ev.routes(d, K4)['pip'], 'unconfirmed')
        put(p, result)
        (d / 'result-files.json').unlink()
        with self.assertRaises(ValueError):
            self.decide(K4, r)

    def test_k4_independent_rc_or_unconfirmed(self):
        d = route_example(self.root, K4)
        r = completed(K4)
        rc = self.root / 'final-rc'
        rc_example(rc, d)
        put(d / 'pip-collection.json', dict(begin_exit=0, exit=2, result_present=False))
        for name in ('result.json', 'events.jsonl'):
            (d / 'pip' / name).unlink()
        put(d / 'check.json', dict(result='PASS', identity=identity(K4), observations=ev.routes(d, K4)))
        self.assertEqual(self.decide(K4, r)['pip'], 'unconfirmed')
        self.assertEqual(self.decide(K4, r, rc)['pip'], 'supported by final RC')
        i = ev.read(rc / 'identity.json')
        put(rc / 'identity.json', {**i, 'commit': COMMIT})
        with self.assertRaises(ValueError):
            self.decide(K4, r, rc)
        put(rc / 'identity.json', i)
        (rc / 'k4/install/result.json').unlink()
        with self.assertRaises(ValueError):
            self.decide(K4, r, rc)
        (d / 'base-after.json').unlink()
        with self.assertRaises(ValueError):
            self.decide(K4, r, rc)

    def test_k4_positive_pip_beats_fallback_and_broken_coverage(self):
        d = route_example(self.root, K4)
        r = completed(K4)
        rc = self.root / 'final-rc'
        rc_example(rc, d)
        p = d / 'pip/result.json'
        good = ev.read(p)
        for key, val in [
            ('pip_count', 1),
            ('status', 'pip-started'),
            ('observed_pip', [{'event': 'pip', 'operation': 'version'}]),
        ]:
            put(p, {**good, 'coverage_valid': False, key: val})
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, 'pip started'):
                self.decide(K4, r, rc)
        put(p, good)
        path = d / 'pip/events.jsonl'
        rows = ev.rows(path.read_bytes())
        altered = rows[:3] + [dict(pid=11, python=c.BASE, event='pip', operation='version')] + rows[3:]
        log(path, altered[:5])
        (d / 'pip-end.bytes').write_text(str(path.stat().st_size))
        log(path, altered)
        with self.assertRaisesRegex(ValueError, 'pip launch'):
            self.decide(K4, r, rc)

    def test_k4_rejects_missing_or_started_lint_target(self):
        d = route_example(self.root, K4)
        p = d / 'launches.jsonl'
        events = ev.rows(p.read_bytes())
        for bad in [events[:-1], events[:2] + [{**events[0], 'window': 'install'}] + events[2:]]:
            log(p, bad)
            with self.assertRaises(ValueError):
                self.decide(K4, completed(K4))
        log(p, events)
        put(d / 'identity.json', {**identity(K4), 'requested_version': c.OTHER})
        with self.assertRaises(ValueError):
            self.decide(K4, completed(K4))

    def test_observer_on_off_execution_is_identical(self):
        # Same startup hook and real shell entry point as the consumer. Keep stdout, stderr and status separately.
        venv = self.root / 'venv'
        subprocess.run([sys.executable, '-m', 'venv', '--without-pip', venv], check=True)
        py = venv / 'bin/python'
        site = Path(
            subprocess.check_output(
                [py, '-I', '-c', "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True
            ).strip()
        )
        # Make the matrix's installed packages visible to this disposable venv.
        import yamllint

        shutil.copytree(Path(yamllint.__file__).parent, site / 'yamllint')
        (site / '_matrix.pth').write_text(
            '\n'.join(p for p in sys.path if p.endswith(('site-packages', 'dist-packages'))) + '\n'
        )
        env = {
            **os.environ,
            'PATH': str(venv / 'bin') + ':' + os.environ['PATH'],
            'PARAM_PYTHON_PATH': '',
            'PARAM_VENV_PATH': str(venv),
            'PARAM_CONFIG_DATA': 'extends: default',
            'PARAM_FORMAT': 'parsable',
            'PARAM_CONFIG_FILE': '',
            'PARAM_STRICT': 'false',
            'PARAM_LIST_FILES': 'false',
            'PARAM_NO_WARNINGS': 'false',
        }
        (self.root / 'error.yml').write_bytes(c.ERROR_BYTES)
        (self.root / 'clean.yml').write_text('---\nmessage: clean\n')
        (self.root / 'window').write_text('l4')
        before = {}
        for enabled in (False, True):
            if enabled:
                (site / '_consumer_control.pth').write_text(
                    f"import runpy; runpy.run_path({str(c.HERE/c.ROUTE_OBSERVER)!r})['observe']({str(self.root)!r})\n"
                )
            for name, expected in [('clean.yml', 0), ('error.yml', 1)]:
                dest = self.root / 'saved.txt'
                p = subprocess.run(
                    ['bash', c.HERE.parent / 'src/scripts/execute.sh'],
                    cwd=self.root,
                    env={**env, 'PARAM_TARGETS': name, 'PARAM_OUTPUT_FILE': str(dest)},
                    capture_output=True,
                )
                result = (p.returncode, p.stdout, p.stderr, dest.read_bytes() if dest.is_file() else None)
                self.assertEqual(p.returncode, expected, p.stderr)
                self.assertEqual(result[3], p.stdout)
                if enabled:
                    self.assertEqual(result, before[name])
                else:
                    before[name] = result
                dest.unlink()
        self.assertTrue(
            {'yamllint', 'prepare', 'forward', 'finalize'}
            <= {r['action'] for r in ev.rows((self.root / 'launches.jsonl').read_bytes())}
        )


if __name__ == '__main__':
    unittest.main()

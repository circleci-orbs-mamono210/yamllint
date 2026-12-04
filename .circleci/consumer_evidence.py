"""Recompute route verdicts from retrieved artifacts, using the same checks as the always-run step."""

import json
import posixpath
from pathlib import Path
import re
import uuid

import consumer_routes as c

require = c.require
K4 = 'k4-managed'


def data(path):
    require(path.is_file() and not path.is_symlink(), 'Missing regular artifact: ' + str(path.name))
    return path.read_bytes()


def read(path):
    return json.loads(data(path))


def rows(raw):
    require(not raw or raw.endswith(b'\n'), 'Truncated launch log')
    return [json.loads(line) for line in raw.splitlines()]


def digest(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def revision(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{40}', value) is not None


def ci_link(url, number, workflow=None):
    require(isinstance(number, str) and re.fullmatch(r'[1-9]\d*', number), 'Missing build number')
    classic = f'https://circleci.com/gh/{c.OWNER}/{c.REPO}/{number}'
    app = rf'https://app\.circleci\.com/pipelines/(?:gh|github)/{c.OWNER}/{c.REPO}/\d+/workflows/{re.escape(str(workflow))}/jobs/{number}'
    require(url == classic or re.fullmatch(app, url or ''), 'CircleCI URL does not identify this build')


def runtime(i, job):
    ubuntu = c.IMAGE[job].startswith('ubuntu:')
    minor = {'ubuntu:24.04': '3.12', 'ubuntu:22.04': '3.10', 'cimg/python:3.14': '3.14'}[c.IMAGE[job]]
    require(
        i['job'] == job
        and i['configured_orb'] == c.ORB
        and i['branch'] == c.BRANCH
        and i['image'] == c.IMAGE[job]
        and re.fullmatch(re.escape(minor) + r'\.\d+', i['python'])
        and i['requested_version'] == c.PRIMARY
        and i['target_python'] == (c.BASE if job in ('k3-base', K4) else str(c.A / 'bin/python')),
        'Runtime or requested target mismatch',
    )
    require(
        i['architecture'] in ('x86_64', 'aarch64') and type(i['uid']) is int and i['uid'] >= 0,
        'Missing runtime user or architecture',
    )
    require(
        isinstance(i['os'], str)
        and re.search(r'\d+\.\d+', i['os'])
        and (not ubuntu or i['os'].startswith('Ubuntu ' + c.IMAGE[job].split(':')[1])),
        'OS mismatch',
    )
    require(
        revision(i['release_commit'])
        and revision(i['consumer_commit'])
        and i['release_commit'] != i['consumer_commit'],
        'Invalid consumer/release revision',
    )
    require(str(uuid.UUID(i['workflow'])) == i['workflow'], 'Invalid workflow ID')
    ci_link(i['job_url'], i['build'], i['workflow'])


def observers(directory, names):
    for name in names:
        expected = c.pins()[name]
        require(
            c.sha(data(directory / name)) == expected == c.sha(data(c.HERE / name)),
            'Observer hash mismatch: ' + name,
        )


def managed(state):
    require(
        state['executable'] == c.BASE
        and state['prefix'] == state['base_prefix'] == '/usr'
        and state['marker'] == '/usr/lib/python3.12/EXTERNALLY-MANAGED'
        and digest(state['marker_sha256'])
        and digest(state['packages_sha256'])
        and state['yamllint'] is None,
        'Managed base identity changed',
    )


def cli(row, exe, prefix, version, via):
    require(
        row['executable'] == exe
        and row['prefix'] == prefix
        and row['version'] == version
        and row['isolated'] == 1
        and row['via_path'] is via
        and row['origin']
        and Path(posixpath.normpath(row['origin'])).is_relative_to(prefix),
        'Wrong yamllint interpreter, module origin, or version',
    )


def selected(directory, job, events):
    target = read(directory / 'primary.json')
    helper = read(directory / 'helper.json')
    base_only = job == 'k3-base'
    prefix = '/usr' if base_only else str(c.A)
    exe = c.BASE if base_only else str(c.A / 'bin/python')
    require(
        target['executable'] == exe
        and target['prefix'] == prefix
        and target['version'] == c.PRIMARY
        and Path(target['origin']).is_relative_to(prefix)
        and ((target['base_prefix'] == prefix) is base_only),
        'Selected environment mismatch',
    )
    if job == 'k1-venv':
        require(
            helper['prefix'] == str(c.HELPER) and helper['executable'] == str(c.HELPER / 'bin/python3'),
            'The independent PATH python3 did not run the output helper',
        )
    else:
        base = read(directory / 'base-before.json')
        require(
            helper['prefix'] == base['prefix']
            and Path(helper['executable']).name.startswith('python')
            and Path(helper['executable']).is_relative_to(helper['prefix']),
            'Unexpected base helper',
        )
    require(
        set(helper['origins']) == {'os', 'stat', 'sys', 'select'}
        and all(
            x in ('built-in', 'frozen') or (isinstance(x, str) and x.startswith('/') and not x.startswith('/tmp/'))
            for x in helper['origins'].values()
        ),
        'Missing isolated helper origins',
    )
    before, after = read(directory / 'base-before.json'), read(directory / 'base-after.json')
    if job in ('k1-venv', 'k2-lint-error'):
        managed(before)
        require(before == after, 'R2 changed the base environment')
    if base_only:
        require(
            before['marker_sha256'] is None
            and after['marker_sha256'] is None
            and after['yamllint'] == target['origin'],
            'R1 is not installed in the unmanaged base',
        )
    calls = [e for e in events if e['action'] == 'yamllint']
    display, preflight = ('display', ['--version']), ('body', ['--version'])
    if job == 'k2-lint-error':
        args = ['--config-data', 'extends: default', '--format', 'parsable', '--', c.ERROR_FILE]
        expected = [display, preflight, ('body', args)]
        require(data(directory / 'lint.txt') == c.ERROR, 'Saved K2 lint diagnostic differs')
    else:
        expected = [
            display,
            preflight,
            ('body', ['--', c.TARGET]),
            display,
            preflight,
            ('body', ['--config-file', str(c.WORK / 'listing.yml'), '--list-files', '--', 'fixtures']),
        ]
        listing = data(directory / 'primary.list')
        require(
            listing.endswith(b'\n') and sorted(listing.splitlines()) == sorted(c.LIST.splitlines()),
            'Saved listing does not identify the selected yamllint version',
        )
    require([(e['step'], e['args']) for e in calls] == expected, 'Missing, reordered or extra selected launch')
    for e in calls:
        cli(e, exe, prefix, c.PRIMARY, False)
        require(
            e['origin'] == target['origin'] and e['base_prefix'] == target['base_prefix'],
            'Selected origin changed',
        )
    helpers = [e for e in events if e['action'] != 'yamllint']
    require(
        [e['action'] for e in helpers] == ['prepare', 'forward', 'finalize'], 'Missing or unexpected save helper'
    )
    require(
        events.index(helpers[0]) > events.index(calls[-2]) and events.index(helpers[-1]) > events.index(calls[-1]),
        'Save helper is attached to the wrong execute step',
    )
    for e in helpers:
        require(
            e['executable'] == helper['executable']
            and e['prefix'] == helper['prefix']
            and e['isolated'] == 1
            and e['origins'] == helper['origins'],
            'Wrong helper interpreter or imports',
        )


def path_lint(events):
    require(
        [(e['action'], e['step'], e['args']) for e in events]
        == [('yamllint', 'display', ['--version']), ('yamllint', 'body', ['--', c.TARGET])],
        'Missing or extra R0e launch',
    )
    for e in events:
        cli(e, str(c.B / 'bin/python'), str(c.B), c.OTHER, True)


def controls(items):
    return (
        isinstance(items, list)
        and bool(items)
        and all(
            r.get('valid') is True and type(r.get('pid')) is int and r['pid'] > 0 and r.get('python')
            for r in items
        )
    )


def pip_zero(result):
    window = result.get('window') or []
    return (
        result.get('observer_sha256') == c.pins()[c.PIP_OBSERVER]
        and result.get('coverage_valid') is True
        and result.get('status') == 'zero'
        and type(result.get('pip_count')) is int
        and result['pip_count'] == 0
        and result.get('observed_pip') == []
        and controls(result.get('opening_controls'))
        and controls(result.get('closing_controls'))
        and len(window) == 2
        and [(e['event'], e['operation'], e['python']) for e in window]
        == [('start', '', c.BASE), ('command', 'inspect-r1', c.BASE)]
        and window[0]['pid'] == window[1]['pid']
    )


def control_events(items):
    return [
        dict(pid=r['pid'], python=r['python'], event=event, operation=op)
        for r in items
        for event, op in [('start', ''), ('pip', 'version')]
    ]


def pip_measure(directory):
    collection = read(directory / 'pip-collection.json')
    require(
        type(collection['exit']) is int
        and type(collection['begin_exit']) is int
        and type(collection['result_present']) is bool,
        'Missing pip collection outcome',
    )
    p = directory / 'pip'
    result = read(p / 'result.json') if (p / 'result.json').exists() else {}
    require(collection['result_present'] == bool(result), 'Missing reported pip result')
    window = result.get('window') or []
    require(
        not (
            collection['exit'] == 1
            or result.get('status') == 'pip-started'
            or result.get('observed_pip')
            or result.get('pip_count')
            or any(r.get('event') == 'pip' for r in window)
        ),
        'pip started during managed install',
    )
    start = read(p / 'begin.json') if (p / 'begin.json').exists() else {}
    raw = data(p / 'events.jsonl') if (p / 'events.jsonl').exists() else b''
    actual = rows(raw)
    bounds = [data(directory / ('pip-' + label + '.bytes')).decode().strip() for label in ('start', 'end')]
    require(all(v == 'unavailable' or v.isdecimal() for v in bounds), 'Invalid pip collection boundary')
    interval = None
    if all(v.isdecimal() for v in bounds):
        left, right = map(int, bounds)
        if 0 <= left <= right <= len(raw):
            try:
                interval = rows(raw[left:right])
            except (ValueError, UnicodeDecodeError):
                pass
    if interval is not None:
        require(not any(r.get('event') == 'pip' for r in interval), 'Raw install interval contains a pip launch')
    opening = start.get('controls') or []
    closing = result.get('closing_controls') or []
    # Subtract only observed control prefixes/suffixes. An extra pip --version inside is still a failure.
    prefix = control_events(opening) if controls(opening) else []
    suffix = control_events(closing) if controls(closing) else []
    begin = len(prefix) if actual[: len(prefix)] == prefix else 0
    end = len(actual) - len(suffix) if suffix and actual[-len(suffix) :] == suffix else len(actual)
    middle = actual[begin:end]
    if interval is None:
        require(
            not any(r.get('event') == 'pip' for r in middle),
            'Raw log contains a possible install-window pip launch',
        )
    if not (
        collection['begin_exit'] == collection['exit'] == 0
        and pip_zero(result)
        and start
        and raw
        and prefix
        and suffix
    ):
        return 'unconfirmed'
    offset = start['offset']
    credible = (
        interval == window
        and str(offset) == bounds[0]
        and 0 < offset <= len(raw)
        and c.sha(raw[:offset]) == start['prefix_sha256']
        and rows(raw[:offset]) == prefix
        and opening == result['opening_controls']
        and [r['python'] for r in opening] == [r['python'] for r in closing]
        and opening[0]['python'] == c.BASE
        and begin == len(prefix)
        and end < len(actual)
        and len(middle) == 3
        and middle[:-1] == window
        and middle[-1]['event'] == 'start'
        and middle[-1]['operation'] == ''
        and middle[-1]['python'] == c.BASE
        and len({r['pid'] for r in opening + closing} | {middle[-1]['pid'], window[0]['pid']})
        == len(opening) + len(closing) + 2
        and not (p / 'write-failed').exists()
        and (p / 'hook.py').is_file()
        and c.sha(data(p / 'hook.py')) == start['observer'][-1] == result['observer_sha256']
    )
    return 'direct' if credible else 'unconfirmed'


def k4(directory, events):
    before, after = (read(directory / ('base-' + when + '.json')) for when in ('before', 'after'))
    managed(before)
    listed = directory / 'results'
    require(
        not listed.exists() or (listed.is_dir() and not listed.is_symlink() and not any(listed.iterdir())),
        'Retrieved unexpected K4 output',
    )
    require(
        before == after and read(directory / 'result-files.json') == [], 'Managed base or result files changed'
    )
    require(
        [e['window'] for e in events] == ['before-control'] * 2 + ['after-control'] * 2,
        'Target/decoy launched during install, or a control is missing',
    )
    for a, b in [events[:2], events[2:]]:
        require(
            a['action'] == b['action'] == 'yamllint'
            and a['executable'] == c.BASE
            and a['prefix'] == '/usr'
            and a['version'] is None
            and a['origin'] is None
            and a['via_path'] is False
            and a['isolated'] == 1
            and a['args'] == b['args'] == ['--version']
            and a['step'] == b['step'] == 'display',
            'Managed base/decoy controls are incomplete',
        )
        cli(b, str(c.B / 'bin/python'), str(c.B), c.OTHER, True)
    return {'K4': 'managed base unchanged; target and decoy excluded', 'pip': pip_measure(directory)}


def routes(directory, job):
    runtime(read(directory / 'identity.json'), job)
    observers(directory / 'observers', [c.ROUTE_OBSERVER] + ([c.PIP_OBSERVER] if job == K4 else []))
    events = rows(data(directory / 'launches.jsonl'))
    require(events and all(type(e['pid']) is int and e['pid'] > 0 for e in events), 'Missing launch records')
    if job == K4:
        return k4(directory, events)
    primary = [e for e in events if e['window'] == 'selected']
    other = [e for e in events if e['window'] == 'path']
    require(events == primary + other, 'Unexpected capture window or order')
    selected(directory, job, primary)
    label = {'k1-venv': 'R2', 'k2-lint-error': 'R2 lint error', 'k3-base': 'R1', 'k5-execute-only': 'R3'}[job]
    result = {label: 'PASS'}
    if job in ('k1-venv', 'k5-execute-only'):
        path_lint(other)
        result['R0e'] = 'PASS'
    else:
        require(not other, 'Unexpected PATH launch')
    return result


def rc_support(directory, release, consumer_url):
    i = read(directory / 'identity.json')
    ci = i['ci']
    require(
        i['commit'] == release
        and i['job'] == ci['CIRCLE_JOB'] == 'route-e04-r2'
        and i['configured_image'] == 'ubuntu:24.04'
        and i['os'].startswith('Ubuntu 24.04')
        and i['python'].startswith('3.12.')
        and ci['CIRCLE_BUILD_URL'] != consumer_url,
        'Independent evidence is not the final release candidate E04 job',
    )
    ci_link(ci['CIRCLE_BUILD_URL'], ci['CIRCLE_BUILD_NUM'], ci['CIRCLE_WORKFLOW_ID'])
    managed(i['base'])
    l1 = read(directory / 'l1-results.json')
    observers(directory / 'observer-files', [c.PIP_OBSERVER, c.ROUTE_OBSERVER])
    require(
        l1['identity'] == i
        and l1['passed'] is True
        and l1['observer_sha256'] == {n: c.pins()[n] for n in (c.ROUTE_OBSERVER, c.PIP_OBSERVER)},
        'RC observer identity mismatch',
    )
    for name, count in [('test-k4-window.py', 5), ('test-route-faults.py', 4)]:
        check = l1['results'][name]
        require(
            l1['assigned'][name] == check['actual'] == check['expected'] == count
            and check['exit'] == 0
            and check['passed'] is True
            and check['sha256'] == c.pins()[name],
            'RC suite did not pass: ' + name,
        )
    path = directory / 'k4'
    require(pip_zero(read(path / 'correct/result.json')), 'RC is missing covered zero-pip measurement')
    comparison = read(path / 'correct/install.json')
    b = comparison['before']
    require(
        b == comparison['after']
        and b['python'] == c.BASE
        and b['prefix'] == b['base_prefix'] == '/usr'
        and b['marker_sha256'] == i['base']['marker_sha256']
        and b['marker'] == i['base']['marker']
        and b['yamllint_found'] is False
        and comparison['decoy_calls'] == 0
        and comparison['exit'] == comparison['off_exit'] == 2
        and comparison['stdout'] == comparison['off_stdout'] == ''
        and comparison['stderr'] == comparison['off_stderr'] == c.REFUSAL + '\n',
        'RC refusal control differs',
    )
    for name in ('version', 'install'):
        bad = read(path / name / 'result.json')
        require(
            bad['observer_sha256'] == c.pins()[c.PIP_OBSERVER]
            and bad['status'] == 'pip-started'
            and any(e['operation'] == name for e in bad['observed_pip']),
            'RC missed pip-' + name + ' control',
        )
    paused = read(path / 'paused/result.json')
    require(
        paused['status'] == 'unconfirmed' and paused['coverage_valid'] is False, 'RC accepted stopped measurement'
    )
    return ci['CIRCLE_BUILD_URL']

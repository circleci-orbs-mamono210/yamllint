#!/usr/bin/env python3
"""Bracket the public R1 install on a disposable managed CPython worker."""
import json
import os
from pathlib import Path
import sys


def observe(log):
    """System-site hook, including under -I. Do not retain the command or environment."""
    if getattr(sys, "_orb_k4_observing", False):
        return
    sys._orb_k4_observing = True

    def record(event, operation=""):
        row = dict(pid=os.getpid(), python=sys.executable, event=event, operation=operation)
        try:
            with open(log, "a", encoding="utf-8") as target:
                target.write(json.dumps(row) + "\n")
        except OSError:
            try:
                Path(log).with_name("write-failed").touch()
            except OSError:
                print("K4 observer: could not write evidence", file=sys.stderr)

    def audit(event, args):
        if event == "cpython.run_command":
            inspect_r1 = sys.argv[1:] == [sys.executable, "R1"]
            record("command", "inspect-r1" if inspect_r1 else "other")
        elif event == "cpython.run_module" and args[0] in ("pip", "yamllint"):
            argv = sys.argv[1:]
            operation = "other"
            if argv in (["--version"], ["-V"]):
                operation = "version"
            elif argv[:1] == ["install"]:
                operation = "install"
            record(args[0], operation)

    sys.addaudithook(audit)
    record("start")


def hook_path():
    import site
    return next(Path(p) for p in site.getsitepackages()
                if p in sys.path and Path(p).is_dir() and os.access(p, os.W_OK)) / "_orb_k4_5565.pth"


def hook_line(work):
    return f"import runpy; runpy.run_path({str(work / 'hook.py')!r})['observe']({str(work / 'events.jsonl')!r})\n"


def digest(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


def fingerprint(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_ctime_ns, digest(path.read_bytes())]


def arm(work):
    hook = hook_path()
    work.mkdir(mode=0o700)
    (work / "hook.py").write_bytes(Path(__file__).read_bytes())
    (work / "events.jsonl").touch(mode=0o600, exist_ok=False)
    stream = hook.open("x", encoding="utf-8")
    try:
        with stream:
            stream.write(hook_line(work))
    except OSError:
        hook.unlink(missing_ok=True)
        raise


def disarm(work):
    hook = hook_path()
    if hook.read_text() != hook_line(work):
        raise ValueError("different active observation directory")
    hook.unlink()


def events(data):
    if data and not data.endswith(b"\n"):
        raise ValueError("incomplete event")
    rows = [json.loads(line) for line in data.splitlines()]
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("pid"), int)
                or not isinstance(row.get("python"), str)
                or row.get("event") not in {"start", "command", "pip", "yamllint"}
                or not isinstance(row.get("operation"), str)):
            raise ValueError("invalid event")
    return rows


def probe_interpreters():
    import shutil
    interpreters = [(sys.executable, ["-I"])]
    if shutil.which("python"):
        interpreters.append((shutil.which("python"), []))
    return interpreters


def valid_control(rows, pid, executable):
    return ([(r["event"], r["operation"]) for r in rows] == [("start", ""), ("pip", "version")]
            and all(r["pid"] == pid and os.path.samefile(r["python"], executable) for r in rows))


def positive_controls(log):
    import subprocess
    results = []
    for executable, flags in probe_interpreters():
        start = log.stat().st_size
        with subprocess.Popen([executable, *flags, "-m", "pip", "--version"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as process:
            try:
                _, err = process.communicate(timeout=45)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise
        rows = events(log.read_bytes()[start:])
        valid = process.returncode == 0 and not err and valid_control(rows, process.pid, executable)
        results.append(dict(python=executable, pid=process.pid, valid=valid))
    return results


def begin(work):
    arm(work)
    try:
        log = work / "events.jsonl"
        controls = positive_controls(log)
        if not all(c["valid"] for c in controls):
            raise ValueError("opening pip control was not observed")
        prefix = log.read_bytes()
        state = dict(offset=len(prefix), prefix_sha256=digest(prefix), log_inode=log.stat().st_ino,
                     hook=fingerprint(hook_path()), observer=fingerprint(work / "hook.py"), controls=controls)
        (work / "begin.json").write_text(json.dumps(state, indent=2) + "\n")
    except Exception:
        disarm(work)
        raise


def end(work):
    import subprocess
    log = work / "events.jsonl"
    result = dict(status="unconfirmed", pip_count=None, observer_sha256=digest(Path(__file__).read_bytes()))
    try:
        start = json.loads((work / "begin.json").read_text())
        data = log.read_bytes()
        offset = start["offset"]
        if not (0 <= offset <= len(data) and digest(data[:offset]) == start["prefix_sha256"]
                and start["log_inode"] == log.stat().st_ino):
            raise ValueError("opening evidence is missing or replaced")
        opening = events(data[:offset])
        controls = start["controls"]
        opening_valid = ([c["python"] for c in controls] == [p for p, _ in probe_interpreters()]
                         and len(opening) == 2 * len(controls)
                         and all(c["valid"] and valid_control(opening[2*i:2*i+2], c["pid"], c["python"])
                                 for i, c in enumerate(controls)))
        rows = events(data[offset:])
        window = [r for r in rows if r["pid"] != os.getpid()]
        pip = [r for r in window if r["event"] == "pip"]
        result.update(window=window, observed_pip=pip, opening_controls=start["controls"])
        # The collector's own startup follows install and is outside its interval.
        collector = [r for r in rows if r["pid"] == os.getpid()]
        starts = [r["pid"] for r in window if r["event"] == "start"]
        actions = [r for r in window if r["event"] != "start"]
        valid_window = (opening_valid and len(collector) == 1 and collector[0]["event"] == "start" and collector[0] == rows[-1]
                        and len(starts) == len(set(starts))
                        and sorted(starts) == sorted(r["pid"] for r in actions)
                        and all(os.path.samefile(r["python"], sys.executable) for r in window)
                        and [r["operation"] for r in actions if r["event"] == "command"] == ["inspect-r1"]
                        and not any(r["event"] == "yamllint" for r in actions))
        result["closing_controls"] = positive_controls(log)
        result["coverage_valid"] = (valid_window and fingerprint(hook_path()) == start["hook"]
                                    and fingerprint(work / "hook.py") == start["observer"]
                                    and start["observer"][-1] == result["observer_sha256"]
                                    and all(c["valid"] for c in result["closing_controls"])
                                    and not (work / "write-failed").exists())
        if result["coverage_valid"]:
            result.update(status="zero" if not pip else "pip-started", pip_count=len(pip))
        elif pip:
            result["status"] = "pip-started"
    except (OSError, ValueError, KeyError, TypeError, StopIteration, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
        if result.get("observed_pip"):
            result["status"] = "pip-started"
    finally:
        try:
            disarm(work)
        except (OSError, ValueError, StopIteration) as exc:
            result.update(cleanup_error=str(exc), coverage_valid=False, pip_count=None)
            result["status"] = "pip-started" if result.get("observed_pip") else "unconfirmed"
    result.setdefault("coverage_valid", False)
    try:
        (work / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    except OSError:
        print("unconfirmed", file=sys.stderr)
        return 2
    print(result["status"])
    return {"zero": 0, "pip-started": 1, "unconfirmed": 2}[result["status"]]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("arm", "disarm", "begin", "end"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    sys.exit({"arm": arm, "disarm": disarm, "begin": begin, "end": end}[args.action](args.directory.resolve()))

#!/usr/bin/env python3
"""Candidate K4 probe for disposable CPython workers. The public install step is unmodified."""
import json
import os
from pathlib import Path
import sys


def observe(log):
    """Called from the selected interpreter's system site, including with -I."""
    def record(event, operation=""):
        row = dict(pid=os.getpid(), python=sys.executable, event=event, operation=operation)
        try:
            with open(log, "a", encoding="utf-8") as target:
                target.write(json.dumps(row) + "\n")
        except OSError:
            # An incomplete record invalidates the observation.
            print("K4 observer: could not write evidence", file=sys.stderr)

    def audit(event, args):
        if event == "cpython.run_command":
            record("command")
        elif event == "cpython.run_module" and args[0] in ("pip", "yamllint"):
            arguments = sys.argv[1:]
            if arguments in (["--version"], ["-V"]):
                operation = "version"
            elif arguments[:1] == ["install"]:
                operation = "install"
            else:
                operation = "other"
            record(args[0], operation)

    sys.addaudithook(audit)
    record("start")


def main():
    import argparse
    import site

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("arm", "disarm"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    work = args.directory.resolve()
    # Only a system site processed by this interpreter can see -I invocations.
    site_dir = next(Path(p) for p in site.getsitepackages() if Path(p).is_dir())
    hook = site_dir / "_orb_k4_5565.pth"
    copy = work / "hook.py"
    log = work / "events.jsonl"
    line = f"import runpy; runpy.run_path({str(copy)!r})['observe']({str(log)!r})\n"
    if args.action == "arm":
        work.mkdir(mode=0o700)
        copy.write_bytes(Path(__file__).read_bytes())
        log.touch(mode=0o600, exist_ok=False)
        with hook.open("x", encoding="utf-8") as output:
            output.write(line)
    else:
        if hook.read_text(encoding="utf-8") != line:
            parser.exit(1, "K4 observer: different active observation directory\n")
        hook.unlink()


if __name__ == "__main__":
    main()

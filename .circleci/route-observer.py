"""Startup hook installed only in the disposable source CI interpreters."""
import atexit
import os
import sys


def observe(directory):
    # Do not load the modules used by the output helper before it runs.
    args = sys.orig_argv[1:]
    window = os.path.join(directory, "window")
    if not os.path.isfile(window):
        return
    helper = sys.argv[0] == "-c" and sys.argv[1:2] in (["prepare"], ["forward"], ["finalize"])
    module = args[:3] == ["-I", "-m", "yamllint"] or args[:2] == ["-m", "yamllint"]
    if not (helper or module):
        return
    # CPython may process a venv site twice during startup.
    if getattr(sys, "_orb_route_observed", False):
        return
    sys._orb_route_observed = True
    with open(window, encoding="utf-8") as stream:
        label = stream.read()

    def finished():
        record = dict(window=label, pid=os.getpid(), executable=sys.executable, prefix=sys.prefix,
                      base_prefix=sys.base_prefix, isolated=sys.flags.isolated)
        if helper:
            record.update(action=sys.argv[1], origins={
                name: getattr(getattr(sys.modules.get(name), "__spec__", None), "origin", None)
                for name in ("os", "select", "stat", "sys")})
        else:
            package = sys.modules.get("yamllint")
            record.update(action="yamllint", args=sys.argv[1:], origin=getattr(package, "__file__", None),
                          version=getattr(package, "__version__", None),
                          step="body" if "PARAM_TARGETS" in os.environ else "display",
                          via_path=os.environ.get("ROUTE_PATH_CLI") == "1")
        import json
        with open(os.path.join(directory, "launches.jsonl"), "a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")

    atexit.register(finished)

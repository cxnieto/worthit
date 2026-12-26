"""headroom app.main --where src: run an async function and see what is worth optimizing."""

import argparse
import importlib
import sys

from .profiler import Profiler


def main(argv=None):
    parser = argparse.ArgumentParser(prog="headroom", description=__doc__)
    parser.add_argument("target", help="module.function, an async function without arguments")
    parser.add_argument("--where", default=".", help="folder with the code you can change")
    parser.add_argument("--faster", type=float, default=50, help="percentage of time removed (default 50)")
    parser.add_argument("--html", help="also write an interactive page")
    args = parser.parse_args(argv)
    sys.path.insert(0, ".")
    module, _, name = args.target.rpartition(".")
    profile = Profiler(args.where).run(getattr(importlib.import_module(module), name)())
    print(profile.text(args.faster / 100))
    if args.html:
        profile.html(args.html)
        print(f"\nWrote {args.html}")

"""Unified CLI entry point for ALO interactive challenges.

Usage:
    python -m tools.challenges [name] [--seed N] [--list]
"""

import argparse
import importlib
import pkgutil
import sys

from . import scenarios
from ._challenge_runner import main_cli


def _discover_scenarios() -> list[str]:
    return sorted(
        info.name
        for info in pkgutil.iter_modules(scenarios.__path__)
        if not info.name.startswith("_")
    )


def main(argv: list[str] | None = None) -> int:
    available = _discover_scenarios()
    parser = argparse.ArgumentParser(
        prog="python -m tools.challenges",
        description="Run an ALO interactive load challenge.",
    )
    parser.add_argument(
        "name",
        nargs="?",
        default="four_apps",
        help=f"Scenario name (default: four_apps). Available: {', '.join(available)}",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List available challenge scenarios and exit.",
    )
    args, remaining = parser.parse_known_args(argv)

    if args.list:
        for name in available:
            print(name)
        return 0

    if args.name not in available:
        print(
            f"Unknown scenario {args.name!r}. Available: {', '.join(available)}",
            file=sys.stderr,
        )
        return 2

    mod = importlib.import_module(f".scenarios.{args.name}", package=__package__)
    # Forward remaining flags (e.g. --seed, --url) to main_cli via sys.argv.
    sys.argv = [f"python -m tools.challenges {args.name}", *remaining]
    main_cli(mod.CONFIG)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

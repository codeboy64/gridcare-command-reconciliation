"""Command line: python -m reconciler <scenario file> [options]"""

import argparse
import json
import sys

from .loader import InvalidMessage, ScenarioFileError, load_scenario, parse_time
from .models import Settings
from .output import to_json_dict
from .reconcile import reconcile


def main(argv: list[str] | None = None) -> int:
    defaults = Settings()
    parser = argparse.ArgumentParser(
        prog="python -m reconciler",
        description="Show which power command is active at a site, and "
                    "whether the site is following it.",
    )
    parser.add_argument("scenario", help="path to the scenario JSON file")
    parser.add_argument(
        "--as-of", type=_time_arg,
        help="check the state at this time, e.g. 2026-08-12T14:15:20Z "
             "(default: the file's own as_of)")
    parser.add_argument(
        "--tolerance-percent", type=float, default=defaults.tolerance_percent,
        help=f"how far over the target still counts as compliant "
             f"(default: {defaults.tolerance_percent:g})")
    parser.add_argument(
        "--ramp-down-seconds", type=int, default=defaults.ramp_down_seconds,
        help=f"time after 'applied' before being over the target counts "
             f"(default: {defaults.ramp_down_seconds})")
    parser.add_argument(
        "--max-reading-age-seconds", type=int,
        default=defaults.max_reading_age_seconds,
        help=f"readings older than this make compliance 'unknown' "
             f"(default: {defaults.max_reading_age_seconds})")
    args = parser.parse_args(argv)

    settings = Settings(
        tolerance_percent=args.tolerance_percent,
        ramp_down_seconds=args.ramp_down_seconds,
        max_reading_age_seconds=args.max_reading_age_seconds,
    )
    try:
        scenario = load_scenario(args.scenario, args.as_of)
    except ScenarioFileError as problem:
        print(f"error: {problem}", file=sys.stderr)
        return 1

    result = reconcile(scenario, settings)
    print(json.dumps(to_json_dict(result), indent=2))
    return 0


def _time_arg(value: str):
    try:
        return parse_time(value)
    except InvalidMessage as problem:
        raise argparse.ArgumentTypeError(str(problem)) from None


if __name__ == "__main__":
    sys.exit(main())

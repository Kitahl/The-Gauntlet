import argparse
import json
from pathlib import Path


def command(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("operation", choices=("recall-premises", "feature-causes"))
    parser.add_argument("--joint", action="store_true")
    parser.add_argument("--lean", type=Path)
    args = parser.parse_args(argv)
    try:
        packet = json.loads(args.input.read_text(encoding="utf8"))
        if args.operation == "feature-causes":
            from .feature_causes import run

            if args.joint or args.lean:
                raise ValueError
            advice = run(packet)
        else:
            from .premise_recall import run

            if (
                not args.lean
                or args.lean.name not in ("lean", "lean.exe")
                or not args.lean.is_absolute()
            ):
                parser.error("Supply the trusted absolute Lean compiler path with --lean")
            advice = run(
                packet, k=8, mode="joint" if args.joint else "typed", lean=args.lean, timeout=10
            )
    except (ValueError, TypeError, KeyError, AttributeError, OSError, RecursionError):
        parser.error("Invalid or unavailable advisory input")
    print(
        json.dumps(
            {
                "authority": "ADVISORY_ONLY",
                "can_execute": False,
                "can_clear_soul": False,
                "advice": advice,
            },
            sort_keys=True,
        )
    )
    return 0

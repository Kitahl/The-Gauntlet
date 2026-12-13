import argparse
import json
import time
from pathlib import Path

from gauntlet_host.specialist import digest, evidence


def command(argv):
    started = time.monotonic_ns()
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument(
        "operation", choices=("recall-premises", "feature-causes", "prove", "order")
    )
    parser.add_argument("--joint", action="store_true")
    parser.add_argument("--lean", type=Path)
    for flag in ("project", "chain", "stock", "replay", "export-proof"):
        parser.add_argument("--" + flag, action="store_true")
    args = parser.parse_args(argv)
    if (
        (args.chain or args.project or args.stock or args.replay or args.export_proof)
        and args.operation != "prove"
    ) or (args.stock and (args.project or args.chain)):
        parser.error("incompatible proof policy")
    try:
        from gauntlet_host.diagnose.decision import unique

        packet = json.loads(args.input.read_text(encoding="utf8"), object_pairs_hook=unique)
        if args.operation == "order":
            from .ordering import solve

            if args.joint or args.lean:
                raise ValueError
            advice = solve(packet)
        elif args.operation == "feature-causes":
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
            if args.operation == "prove":
                from .goals import prove

                if args.joint:
                    raise ValueError
                advice = prove(
                    packet,
                    args.lean,
                    project=args.project,
                    chain=args.chain,
                    stock=args.stock,
                    replay=args.replay,
                    export=args.export_proof,
                )
            else:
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
                "evidence": evidence(
                    digest(
                        packet.get(
                            "statement", packet.get("goal", packet.get("contrast_plan", packet))
                        )
                    ),
                    digest(packet),
                    args.operation + ("-joint" if args.joint else ""),
                    "VERIFIED"
                    if advice["status"]
                    in ("CHECKED", "VERIFIED_SCOPED_IMPLICATION", "UNIQUE_ANSWER")
                    else "OBSERVED"
                    if advice["status"] == "COMPLETE_DECLARED_CENSUS"
                    else "UNKNOWN",
                    advice,
                    started,
                    1,
                ),
            },
            sort_keys=True,
        )
    )
    return 0

import argparse
import json
from pathlib import Path


def command(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args(argv)
    from .contrast_plan import plan
    from .fault_discrimination import diagnose_payload

    try:
        packet = json.loads(args.input.read_text(encoding="utf8"))
        if not isinstance(packet, dict) or set(packet) - {
            "factorial_trials",
            "domain_probes",
            "contrast_plan",
        }:
            raise ValueError
        for field in ("factorial_trials", "domain_probes"):
            rows = packet.get(field, [])
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise ValueError
        diagnosis = diagnose_payload(packet)
        advice = {"diagnosis": diagnosis}
        if "contrast_plan" in packet:
            params = packet["contrast_plan"]
            proposal = plan(params)
            proposal["observations"] = params["observations"]
            advice["contrast_plan"] = proposal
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

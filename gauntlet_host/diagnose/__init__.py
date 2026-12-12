import argparse
import json
import time
from pathlib import Path

from gauntlet_host.specialist import digest, evidence


def command(argv):
    started = time.monotonic_ns()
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
            "fault_model",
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
            if proposal["status"] == "MODEL_MISSPECIFIED" and "fault_model" in packet:
                from .revise import revise

                advice["revision_plan"] = revise(params, packet["fault_model"])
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
                    "diagnose",
                    "PROPOSED"
                    if advice.get("revision_plan", {}).get("next_probe")
                    or advice.get("contrast_plan", {}).get("next_probe")
                    else "OBSERVED"
                    if diagnosis["status"] == "PASS"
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

import argparse
import json
import time
from pathlib import Path

from gauntlet_host.specialist import digest, evidence


def command(argv):
    started = time.monotonic_ns()
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--consistent", action="store_true")
    parser.add_argument("--construct-actions", action="store_true")
    parser.add_argument("--proposal", type=Path)
    parser.add_argument("--task-id", default="offline")
    args = parser.parse_args(argv)
    from .decision import record, render, unique

    if args.proposal and not args.consistent:
        parser.error("--proposal requires --consistent")
    from .contrast_plan import plan
    from .fault_discrimination import diagnose_payload

    try:
        packet = json.loads(args.input.read_text(encoding="utf8"), object_pairs_hook=unique)
        if args.construct_actions:
            from .actions import propose

            if args.consistent or args.proposal or set(packet) != {"action_search"}:
                raise ValueError
            result = propose(packet["action_search"])
            print(
                json.dumps(
                    dict(
                        authority="ADVISORY_ONLY",
                        can_execute=False,
                        can_clear_soul=False,
                        can_release=False,
                        advice=result,
                        evidence=evidence(
                            digest(packet["action_search"]["frame"]),
                            digest(packet),
                            "point-search",
                            "PROPOSED" if result["choice"] else "UNKNOWN",
                            result,
                            started,
                            1,
                        ),
                    )
                )
            )
            return 0
        if args.consistent and "contrast_plan" not in packet:
            raise ValueError
        proposed = (
            json.loads(args.proposal.read_text(encoding="utf8"), object_pairs_hook=unique)
            if args.proposal
            else None
        )
        if not isinstance(packet, dict) or set(packet) - {
            "factorial_trials",
            "domain_probes",
            "contrast_plan",
            "fault_model",
            "feedback",
        }:
            raise ValueError
        for field in ("factorial_trials", "domain_probes"):
            rows = packet.get(field, [])
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise ValueError
        diagnosis = diagnose_payload(packet)
        advice = {"diagnosis": diagnosis}
        if "feedback" in packet:
            from .feedback import feedback

            advice["contrast_plan"] = feedback(packet)
        elif "contrast_plan" in packet:
            params = packet["contrast_plan"]
            proposal = plan(params, audit=args.consistent)
            proposal["observations"] = params["observations"]
            advice["contrast_plan"] = proposal
            if proposal["status"] == "MODEL_MISSPECIFIED" and "fault_model" in packet:
                from .revise import revise

                advice["revision_plan"] = revise(
                    params, packet["fault_model"], audit=args.consistent
                )
    except (ValueError, TypeError, KeyError, AttributeError, OSError, RecursionError):
        parser.error("Invalid or unavailable advisory input")
    result = {
        "authority": "ADVISORY_ONLY",
        "can_execute": False,
        "can_clear_soul": False,
        "advice": advice,
        "evidence": evidence(
            digest(
                packet.get("statement", packet.get("goal", packet.get("contrast_plan", packet)))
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
    }
    if args.consistent:
        bound = record(packet, advice, result["evidence"], args.task_id)
        result.update(decision=bound, final_answer=render(bound, proposed))
    print(json.dumps(result, sort_keys=True))
    return 0

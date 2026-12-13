"""Bound decision view for a single deterministic objective."""

import sys
from pathlib import Path
from uuid import uuid4

from gauntlet_host.specialist import digest


def unique(items):
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("Duplicate field")
    return result


def record(packet, advice, receipt, task_id):
    plan = advice.get("revision_plan", advice.get("contrast_plan", {}))
    params = packet["contrast_plan"]
    current = advice["contrast_plan"] if "feedback" in packet else params
    attempts = {o["id"]: o["outcome"] for o in current["observations"]}
    probes = params["probes"]
    costs = {p["id"]: p["cost"] for p in probes}
    return dict(
        schema="bastion.probe.v1",
        task_id=task_id,
        attempt_id=uuid4().hex,
        authority="ADVISORY_ONLY",
        input_digest=digest(packet),
        source=receipt["evidence_ref"],
        implementation=digest(
            [
                Path(__file__).with_name(n + ".py").read_text(encoding="utf8")
                for n in ("contrast_plan", "revise", "decision", "progress", "feedback")
            ]
        ),
        environment=sys.implementation.cache_tag,
        objective="separated_pairs_per_unit.v1",
        unit="probe_unit",
        remaining_budget=current["remaining_budget"],
        # remaining_budget is already net of past trials.
        spent=current["spent"] if "feedback" in packet else sum(costs[x] for x in attempts),
        observations=attempts,
        choices=plan.get("choices", []),
        selected=plan.get("next_probe"),
        hypothesis_count=(
            None
            if plan.get("status") == "SEARCH_BOUND"
            else len(plan.get("proposed", plan.get("surviving_hypotheses", [])))
        ),
        basis="proposed" if "revision_plan" in advice else "surviving",
        status=plan.get("status", "UNKNOWN"),
        unknown=[k for k, v in attempts.items() if v not in {"MET", "NOT_MET"}],
    )


def render(bound, proposed=None):
    winner = bound["selected"]
    if winner is None:
        return {
            "status": "UNRESOLVED",
            "reason": bound["status"],
            "choice": None,
            "text": "No affordable distinguishing probe.",
        }
    choice = dict(
        winner,
        input_digest=bound["input_digest"],
        objective=bound["objective"],
        hypothesis_count=bound["hypothesis_count"],
        basis=bound["basis"],
    )
    status = "CALCULATED"
    if proposed is not None:
        status = "MATCH" if digest(proposed) == digest(choice) else "DISAGREEMENT"
    return dict(
        status=status,
        choice=choice,
        ratio=[winner["separated_pairs"], winner["cost"]],
        text=(
            f"{winner['id']} separates {winner['separated_pairs']} pairs for "
            f"{winner['cost']} probe units. Advisory only."
        ),
    )
